// src/pages/ScreenShare/index.tsx
import { useState, useEffect, useRef, useCallback } from 'react';
import {
  MonitorPlay,
  Radio,
  Square,
  Copy,
  Check,
  RefreshCw,
  Users,
  Lock,
  Globe,
  Pause,
  Play,
  ArrowLeftRight,
  UserX,
  Maximize2,
  Minimize2,
  Camera,
  Volume2,
  VolumeX,
  ZoomIn,
  ZoomOut,
  Wifi,
  Smartphone,
  LogOut,
  AlertCircle,
  MousePointer2,
  Plug,
  PlugZap,
  ShieldAlert
} from 'lucide-react';
import { api } from '../../utils/api';
import { useAuthStore } from '../../store/useAuthStore';
import ViewStatePanel from '../../components/common/ViewStatePanel';

type QualityPresetKey = 'doc' | 'balanced' | 'smooth';

interface QualityPreset {
  key: QualityPresetKey;
  label: string;
  desc: string;
  width: number;
  height: number;
  fps: number;
  maxBitrate: number;
  contentHint: 'detail' | 'motion';
}

const QUALITY_PRESETS: QualityPreset[] = [
  {
    key: 'doc',
    label: '文档/代码清晰 (推荐)',
    desc: '1080p · 10fps · 低带宽文字极清',
    width: 1920,
    height: 1080,
    fps: 10,
    maxBitrate: 900_000,
    contentHint: 'detail'
  },
  {
    key: 'balanced',
    label: '均衡演示',
    desc: '720p · 20fps · 流畅与清晰兼顾',
    width: 1280,
    height: 720,
    fps: 20,
    maxBitrate: 1_400_000,
    contentHint: 'detail'
  },
  {
    key: 'smooth',
    label: '高流畅演示',
    desc: '1080p · 30fps · 适合视频与动画',
    width: 1920,
    height: 1080,
    fps: 30,
    maxBitrate: 2_800_000,
    contentHint: 'motion'
  }
];

interface ShareableUser {
  id: string;
  username: string;
  name: string;
  role: string;
}

interface ActiveRoomSummary {
  roomId: string;
  hostName: string;
  hostUsername: string;
  allowMode: 'code' | 'users';
  qualityLabel: string;
  createdAt: string;
  isSelfDevice: boolean;
  viewerCount: number;
}

interface ViewerEntry {
  clientId: string;
  userId: string;
  name: string;
  username: string;
  role: string;
  joinedAt: string;
  connState: string;
}

interface HostPeerSlot {
  pc: RTCPeerConnection;
  dc: RTCDataChannel | null;
  pendingIce: RTCIceCandidateInit[];
  viewer: ViewerEntry;
  offerTimer: number | null;
  disconnectTimer: number | null;
  iceRestartCount: number;
}

const DEFAULT_AGENT_PORT = '19876';
const DEFAULT_AGENT_TOKEN = 'dcm_remote_2026';

export default function ScreenShare() {
  const { currentUser } = useAuthStore();
  const isGuest = currentUser?.role === 'guest';
  const canCaptureScreen =
    typeof navigator !== 'undefined' &&
    Boolean(navigator.mediaDevices && navigator.mediaDevices.getDisplayMedia);

  // 当前工作模式：idle (大厅) | host (正在共享) | viewer (正在观看)
  const [mode, setMode] = useState<'idle' | 'host' | 'viewer'>('idle');
  const [statusToast, setStatusToast] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  // 大厅状态：可邀请用户列表、可一键加入的活跃房间、6位房间码输入框
  const [shareableUsers, setShareableUsers] = useState<ShareableUser[]>([]);
  const [activeRooms, setActiveRooms] = useState<ActiveRoomSummary[]>([]);
  const [isLoadingRooms, setIsLoadingRooms] = useState(false);
  const [roomsError, setRoomsError] = useState<string | null>(null);
  const [hasLoadedRooms, setHasLoadedRooms] = useState(false);
  const hasLoadedRoomsRef = useRef(false);
  const [joinCodeInput, setJoinCodeInput] = useState('');
  const [isBusy, setIsBusy] = useState(false);

  // 发起共享配置
  const [qualityKey, setQualityKey] = useState<QualityPresetKey>('doc');
  const [shareAudio, setShareAudio] = useState(false);
  const [allowMode, setAllowMode] = useState<'code' | 'users'>('code');
  const [selectedUserIds, setSelectedUserIds] = useState<string[]>([]);

  // 共享方（Host）运行态
  const [hostRoomId, setHostRoomId] = useState('');
  const [hostPaused, setHostPaused] = useState(false);
  const [hostReconnecting, setHostReconnecting] = useState(false);
  const [viewers, setViewers] = useState<ViewerEntry[]>([]);
  const [copiedRoomCode, setCopiedRoomCode] = useState(false);

  // Host 侧本地键鼠控制代理状态（方案 A）
  const [agentPort, setAgentPort] = useState<string>(
    () => localStorage.getItem('screen_agent_port') || DEFAULT_AGENT_PORT
  );
  const [agentToken, setAgentToken] = useState<string>(
    () => localStorage.getItem('screen_agent_token') || DEFAULT_AGENT_TOKEN
  );
  const [agentConnected, setAgentConnected] = useState(false);
  const [agentConnecting, setAgentConnecting] = useState(false);
  const [remoteControlEnabled, setRemoteControlEnabled] = useState(false);

  // 观看方（Viewer）运行态
  const [viewerRoomId, setViewerRoomId] = useState('');
  const [viewerHostInfo, setViewerHostInfo] = useState<{
    name: string;
    username: string;
    qualityLabel: string;
  } | null>(null);
  const [viewerConnState, setViewerConnState] = useState<string>('正在连接...');
  const [remotePaused, setRemotePaused] = useState(false);
  const [isMuted, setIsMuted] = useState(true);
  const [zoomMode, setZoomMode] = useState<'fit' | 'actual'>('fit');
  const [isFullscreen, setIsFullscreen] = useState(false);
  const [liveStats, setLiveStats] = useState<{
    width: number;
    height: number;
    fps: number;
    transport: string;
  }>({ width: 0, height: 0, fps: 0, transport: '检测中' });

  // Viewer 侧远程键鼠控制状态（方案 A）
  const [viewerControlAllowed, setViewerControlAllowed] = useState(false);
  const [viewerDataChannelReady, setViewerDataChannelReady] = useState(false);
  const [viewerControlActive, setViewerControlActive] = useState(false);

  // 底层 Ref 管理
  const localVideoRef = useRef<HTMLVideoElement>(null);
  const remoteVideoRef = useRef<HTMLVideoElement>(null);
  const viewerStageRef = useRef<HTMLDivElement>(null);

  const localStreamRef = useRef<MediaStream | null>(null);
  const wsRef = useRef<WebSocket | null>(null);
  const pingTimerRef = useRef<number | null>(null);
  const statsTimerRef = useRef<number | null>(null);
  const iceServersRef = useRef<RTCIceServer[]>([]);

  const hostPeersRef = useRef<Map<string, HostPeerSlot>>(new Map());
  const viewerPcRef = useRef<RTCPeerConnection | null>(null);
  const viewerDcRef = useRef<RTCDataChannel | null>(null);
  const viewerPendingIceRef = useRef<RTCIceCandidateInit[]>([]);

  const hostRoomIdRef = useRef<string>('');
  const hostPausedRef = useRef<boolean>(false);
  const hostIntentionalStopRef = useRef<boolean>(false);
  const hostReconnectAttemptsRef = useRef<number>(0);
  const hostReconnectTimerRef = useRef<number | null>(null);
  const qualityKeyRef = useRef<QualityPresetKey>(qualityKey);

  const viewerOfferTimerRef = useRef<number | null>(null);
  const viewerOfferRetriesRef = useRef<number>(0);
  const viewerDisconnectTimerRef = useRef<number | null>(null);
  const viewerReconnectRetriesRef = useRef<number>(0);
  const viewerReceivedOfferRef = useRef<boolean>(false);

  const localAgentWsRef = useRef<WebSocket | null>(null);
  const remoteControlEnabledRef = useRef<boolean>(false);
  const agentConnectedRef = useRef<boolean>(false);
  const lastMouseMoveTsRef = useRef<number>(0);
  const lastWheelTsRef = useRef<number>(0);
  const toastTimerRef = useRef<number | null>(null);

  useEffect(() => {
    qualityKeyRef.current = qualityKey;
  }, [qualityKey]);

  useEffect(() => {
    remoteControlEnabledRef.current = remoteControlEnabled;
  }, [remoteControlEnabled]);

  useEffect(() => {
    agentConnectedRef.current = agentConnected;
  }, [agentConnected]);

  const showToast = useCallback((msg: string, ms = 2800) => {
    if (toastTimerRef.current !== null) {
      window.clearTimeout(toastTimerRef.current);
    }
    setStatusToast(msg);
    toastTimerRef.current = window.setTimeout(() => {
      setStatusToast(null);
      toastTimerRef.current = null;
    }, ms);
  }, []);

  // 拉取活跃房间列表（含加载与错误态）
  const fetchRooms = useCallback(
    async (silent = false) => {
      if (isGuest) {
        setActiveRooms([]);
        hasLoadedRoomsRef.current = true;
        setHasLoadedRooms(true);
        setRoomsError(null);
        return;
      }
      if (!silent) {
        setIsLoadingRooms(true);
        setRoomsError(null);
      }
      try {
        const list = await api.screen.listRooms();
        setActiveRooms(list || []);
        hasLoadedRoomsRef.current = true;
        setHasLoadedRooms(true);
        setRoomsError(null);
      } catch (err) {
        if (!silent || !hasLoadedRoomsRef.current) {
          setRoomsError(
            err instanceof Error ? err.message : '加载活跃共享会话失败，请稍后重试'
          );
        }
      } finally {
        if (!silent) setIsLoadingRooms(false);
      }
    },
    [isGuest]
  );

  useEffect(() => {
    if (!isGuest) {
      api.files.getShareableUsers().then(setShareableUsers).catch(() => {});
      void Promise.resolve().then(() => {
        void fetchRooms(false);
      });
    }
  }, [isGuest, fetchRooms]);

  useEffect(() => {
    if (mode !== 'idle' || isGuest) return;
    const timer = window.setInterval(() => void fetchRooms(true), 4000);
    return () => window.clearInterval(timer);
  }, [mode, isGuest, fetchRooms]);

  useEffect(() => {
    const onFsChange = () => {
      setIsFullscreen(Boolean(document.fullscreenElement));
    };
    document.addEventListener('fullscreenchange', onFsChange);
    return () => document.removeEventListener('fullscreenchange', onFsChange);
  }, []);

  const clearHostSlotTimers = (slot: HostPeerSlot) => {
    if (slot.offerTimer !== null) {
      window.clearTimeout(slot.offerTimer);
      slot.offerTimer = null;
    }
    if (slot.disconnectTimer !== null) {
      window.clearTimeout(slot.disconnectTimer);
      slot.disconnectTimer = null;
    }
  };

  const clearViewerTimers = () => {
    if (viewerOfferTimerRef.current !== null) {
      window.clearTimeout(viewerOfferTimerRef.current);
      viewerOfferTimerRef.current = null;
    }
    if (viewerDisconnectTimerRef.current !== null) {
      window.clearTimeout(viewerDisconnectTimerRef.current);
      viewerDisconnectTimerRef.current = null;
    }
  };

  // 向观看端广播 Host 远控权限状态
  const broadcastControlState = useCallback(
    (enabled: boolean, connected: boolean, targetClientId?: string) => {
      if (wsRef.current?.readyState === WebSocket.OPEN) {
        wsRef.current.send(
          JSON.stringify({
            type: 'control_state',
            enabled,
            agentConnected: connected,
            ...(targetClientId ? { targetClientId } : {})
          })
        );
      }
    },
    []
  );

  // 断开 Host 本地控制代理连接
  const disconnectLocalAgent = useCallback(
    (silent = false) => {
      if (localAgentWsRef.current) {
        try {
          if (localAgentWsRef.current.readyState === WebSocket.OPEN) {
            localAgentWsRef.current.send(JSON.stringify({ t: 'release_all' }));
          }
          localAgentWsRef.current.close();
        } catch {
          // ignore
        }
        localAgentWsRef.current = null;
      }
      setAgentConnected(false);
      setAgentConnecting(false);
      setRemoteControlEnabled(false);
      agentConnectedRef.current = false;
      remoteControlEnabledRef.current = false;
      broadcastControlState(false, false);
      if (!silent) showToast('已断开本地键鼠控制代理');
    },
    [broadcastControlState, showToast]
  );

  // 连接本机运行的 remote_control_agent.py（方案 A）
  const connectLocalAgent = useCallback(() => {
    const cleanPort = agentPort.replace(/\D/g, '') || DEFAULT_AGENT_PORT;
    const cleanToken = agentToken.trim();
    localStorage.setItem('screen_agent_port', cleanPort);
    localStorage.setItem('screen_agent_token', cleanToken);

    if (localAgentWsRef.current) {
      try {
        localAgentWsRef.current.close();
      } catch {
        // ignore
      }
      localAgentWsRef.current = null;
    }

    setAgentConnecting(true);
    setErrorMsg(null);
    const qs = cleanToken ? `?token=${encodeURIComponent(cleanToken)}` : '';
    const ws = new WebSocket(`ws://127.0.0.1:${cleanPort}${qs}`);
    localAgentWsRef.current = ws;

    const connectTimeout = window.setTimeout(() => {
      if (ws.readyState !== WebSocket.OPEN) {
        try {
          ws.close();
        } catch {
          // ignore
        }
        setAgentConnecting(false);
        setErrorMsg(
          `未能连接本地远控代理 (127.0.0.1:${cleanPort})，请确认已在本机启动 remote_control_agent.py`
        );
      }
    }, 4000);

    ws.onopen = () => {
      window.clearTimeout(connectTimeout);
      setAgentConnecting(false);
      setAgentConnected(true);
      agentConnectedRef.current = true;
      showToast('✅ 已连接本地键鼠控制代理，可开启“允许观看方控制”');
      broadcastControlState(remoteControlEnabledRef.current, true);
    };

    ws.onmessage = (evt) => {
      try {
        const msg = JSON.parse(String(evt.data || '{}'));
        if (msg.type === 'emergency_stop') {
          setRemoteControlEnabled(false);
          remoteControlEnabledRef.current = false;
          broadcastControlState(false, true);
          showToast('⚠️ 已触发本地紧急热键，远程控制已立即关闭', 3500);
        }
      } catch {
        // ignore
      }
    };

    ws.onerror = () => {
      window.clearTimeout(connectTimeout);
      setAgentConnecting(false);
      setAgentConnected(false);
      agentConnectedRef.current = false;
    };

    ws.onclose = () => {
      window.clearTimeout(connectTimeout);
      if (localAgentWsRef.current === ws) {
        localAgentWsRef.current = null;
      }
      const wasConnected = agentConnectedRef.current;
      setAgentConnecting(false);
      setAgentConnected(false);
      setRemoteControlEnabled(false);
      agentConnectedRef.current = false;
      remoteControlEnabledRef.current = false;
      broadcastControlState(false, false);
      if (wasConnected) {
        showToast('本地键鼠控制代理已断开，远程控制已自动关闭');
      }
    };
  }, [agentPort, agentToken, broadcastControlState, showToast]);

  // 统一清理所有 WebRTC / WebSocket / 媒体流 / 代理资源
  const cleanupSession = useCallback(
    (notifyServerClose = false) => {
      hostIntentionalStopRef.current = true;
      if (hostReconnectTimerRef.current !== null) {
        window.clearTimeout(hostReconnectTimerRef.current);
        hostReconnectTimerRef.current = null;
      }
      if (pingTimerRef.current !== null) {
        window.clearInterval(pingTimerRef.current);
        pingTimerRef.current = null;
      }
      if (statsTimerRef.current !== null) {
        window.clearInterval(statsTimerRef.current);
        statsTimerRef.current = null;
      }
      clearViewerTimers();

      if (viewerDcRef.current) {
        try {
          if (viewerDcRef.current.readyState === 'open') {
            viewerDcRef.current.send(JSON.stringify({ t: 'release_all' }));
          }
          viewerDcRef.current.close();
        } catch {
          // ignore
        }
        viewerDcRef.current = null;
      }

      disconnectLocalAgent(true);

      if (wsRef.current) {
        try {
          if (notifyServerClose && wsRef.current.readyState === WebSocket.OPEN) {
            wsRef.current.send(JSON.stringify({ type: 'stop_share' }));
          }
          wsRef.current.close();
        } catch {
          // ignore
        }
        wsRef.current = null;
      }

      hostPeersRef.current.forEach((slot) => {
        clearHostSlotTimers(slot);
        try {
          slot.dc?.close();
          slot.pc.close();
        } catch {
          // ignore
        }
      });
      hostPeersRef.current.clear();

      if (viewerPcRef.current) {
        try {
          viewerPcRef.current.close();
        } catch {
          // ignore
        }
        viewerPcRef.current = null;
      }
      viewerPendingIceRef.current = [];
      viewerReceivedOfferRef.current = false;

      if (localStreamRef.current) {
        localStreamRef.current.getTracks().forEach((t) => t.stop());
        localStreamRef.current = null;
      }

      if (localVideoRef.current) localVideoRef.current.srcObject = null;
      if (remoteVideoRef.current) remoteVideoRef.current.srcObject = null;

      if (notifyServerClose && hostRoomIdRef.current) {
        api.screen.closeRoom(hostRoomIdRef.current).catch(() => {});
      }
      hostRoomIdRef.current = '';
      hostPausedRef.current = false;
      hostReconnectAttemptsRef.current = 0;

      setHostRoomId('');
      setHostPaused(false);
      setHostReconnecting(false);
      setViewers([]);
      setViewerRoomId('');
      setViewerHostInfo(null);
      setRemotePaused(false);
      setViewerControlAllowed(false);
      setViewerDataChannelReady(false);
      setViewerControlActive(false);
      setLiveStats({ width: 0, height: 0, fps: 0, transport: '检测中' });
      setMode('idle');
    },
    [disconnectLocalAgent]
  );

  useEffect(() => {
    return () => {
      if (toastTimerRef.current !== null) window.clearTimeout(toastTimerRef.current);
      cleanupSession(true);
    };
  }, [cleanupSession]);

  useEffect(() => {
    if (mode === 'host' && localVideoRef.current && localStreamRef.current) {
      localVideoRef.current.srcObject = localStreamRef.current;
      localVideoRef.current.play().catch(() => {});
    }
  }, [mode]);

  const syncViewersState = () => {
    const arr = Array.from(hostPeersRef.current.values()).map((s) => s.viewer);
    setViewers(arr);
  };

  // 向单个观看者发送 Offer（支持首次协商与 ICE Restart 重建）
  const sendOfferToViewer = useCallback(async (viewerId: string, iceRestart = false) => {
    const slot = hostPeersRef.current.get(viewerId);
    const ws = wsRef.current;
    if (!slot || !ws || ws.readyState !== WebSocket.OPEN) return;

    if (slot.offerTimer !== null) {
      window.clearTimeout(slot.offerTimer);
      slot.offerTimer = null;
    }

    try {
      const offer = await slot.pc.createOffer(iceRestart ? { iceRestart: true } : undefined);
      await slot.pc.setLocalDescription(offer);
      ws.send(
        JSON.stringify({
          type: 'offer',
          targetClientId: viewerId,
          sdp: offer
        })
      );

      // Offer 应答看门狗：5 秒仍停留在 have-local-offer 则自动 ICE Restart 重发
      slot.offerTimer = window.setTimeout(() => {
        const cur = hostPeersRef.current.get(viewerId);
        if (!cur) return;
        if (cur.pc.signalingState === 'have-local-offer' && cur.iceRestartCount < 3) {
          cur.iceRestartCount += 1;
          cur.viewer = { ...cur.viewer, connState: `握手重试 (${cur.iceRestartCount}/3)` };
          syncViewersState();
          void sendOfferToViewer(viewerId, true);
        }
      }, 5000);
    } catch (err) {
      console.error('创建或发送 Offer 失败:', err);
    }
  }, []);

  // 为共享方单个观看者建立点对点连接（含 DataChannel 与断流自动 ICE Restart）
  const createHostPeerForViewer = useCallback(
    async (viewer: ViewerEntry, forceRecreate = false) => {
      const stream = localStreamRef.current;
      const ws = wsRef.current;
      if (!stream || !ws || ws.readyState !== WebSocket.OPEN) return;

      const existing = hostPeersRef.current.get(viewer.clientId);
      if (existing) {
        const st = existing.pc.connectionState;
        // Host WS 自动重连后后端会重放 viewer_joined：若原 P2P 已连通且非强制重建，保持无感不断线
        if (!forceRecreate && (st === 'connected' || st === 'connecting')) {
          broadcastControlState(
            remoteControlEnabledRef.current,
            agentConnectedRef.current,
            viewer.clientId
          );
          return;
        }
        clearHostSlotTimers(existing);
        try {
          existing.dc?.close();
          existing.pc.close();
        } catch {
          // ignore
        }
        hostPeersRef.current.delete(viewer.clientId);
      }

      const pc = new RTCPeerConnection({
        iceServers: iceServersRef.current,
        iceCandidatePoolSize: 4
      });
      const preset =
        QUALITY_PRESETS.find((p) => p.key === qualityKeyRef.current) || QUALITY_PRESETS[0];

      // 建立远程键鼠控制 DataChannel（方案 A）
      const dc = pc.createDataChannel('remote-control', { ordered: true });
      dc.onmessage = (evt) => {
        if (!remoteControlEnabledRef.current) return;
        const agentWs = localAgentWsRef.current;
        if (agentWs && agentWs.readyState === WebSocket.OPEN) {
          agentWs.send(String(evt.data));
        }
      };

      const slot: HostPeerSlot = {
        pc,
        dc,
        pendingIce: [],
        viewer: { ...viewer, connState: '建立连接中' },
        offerTimer: null,
        disconnectTimer: null,
        iceRestartCount: 0
      };
      hostPeersRef.current.set(viewer.clientId, slot);
      syncViewersState();

      stream.getTracks().forEach((track) => {
        if (track.kind === 'video' && 'contentHint' in track) {
          try {
            (track as MediaStreamTrack & { contentHint: string }).contentHint =
              preset.contentHint;
          } catch {
            // ignore
          }
        }
        const sender = pc.addTrack(track, stream);
        if (track.kind === 'video') {
          const params = sender.getParameters();
          if (!params.encodings || params.encodings.length === 0) {
            params.encodings = [{}];
          }
          params.encodings[0].maxBitrate = preset.maxBitrate;
          params.encodings[0].maxFramerate = preset.fps;
          sender.setParameters(params).catch(() => {});
        }
      });

      pc.onicecandidate = (event) => {
        if (event.candidate && wsRef.current?.readyState === WebSocket.OPEN) {
          wsRef.current.send(
            JSON.stringify({
              type: 'ice',
              targetClientId: viewer.clientId,
              candidate: event.candidate.toJSON()
            })
          );
        }
      };

      pc.onconnectionstatechange = () => {
        const target = hostPeersRef.current.get(viewer.clientId);
        if (!target) return;
        const st = pc.connectionState;

        if (st === 'connected') {
          clearHostSlotTimers(target);
          target.iceRestartCount = 0;
          target.viewer = { ...target.viewer, connState: '已连接' };
          syncViewersState();
          broadcastControlState(
            remoteControlEnabledRef.current,
            agentConnectedRef.current,
            viewer.clientId
          );
          return;
        }

        if (st === 'disconnected') {
          target.viewer = { ...target.viewer, connState: '网络波动，自动恢复中' };
          syncViewersState();
          if (target.disconnectTimer === null) {
            target.disconnectTimer = window.setTimeout(() => {
              const cur = hostPeersRef.current.get(viewer.clientId);
              if (!cur) return;
              cur.disconnectTimer = null;
              if (
                (cur.pc.connectionState === 'disconnected' ||
                  cur.pc.connectionState === 'failed') &&
                cur.iceRestartCount < 3
              ) {
                cur.iceRestartCount += 1;
                cur.viewer = {
                  ...cur.viewer,
                  connState: `自动重连 (${cur.iceRestartCount}/3)`
                };
                syncViewersState();
                void sendOfferToViewer(viewer.clientId, true);
              }
            }, 4000);
          }
          return;
        }

        if (st === 'failed') {
          if (target.iceRestartCount < 3) {
            target.iceRestartCount += 1;
            target.viewer = {
              ...target.viewer,
              connState: `通道重建 (${target.iceRestartCount}/3)`
            };
            syncViewersState();
            void sendOfferToViewer(viewer.clientId, true);
          } else {
            target.viewer = { ...target.viewer, connState: '连接失败' };
            syncViewersState();
          }
          return;
        }

        const map: Record<string, string> = {
          new: '初始化',
          connecting: '建立连接中',
          closed: '已断开'
        };
        target.viewer = { ...target.viewer, connState: map[st] || st };
        syncViewersState();
      };

      await sendOfferToViewer(viewer.clientId, false);
      if (hostPausedRef.current && wsRef.current?.readyState === WebSocket.OPEN) {
        wsRef.current.send(JSON.stringify({ type: 'host_paused', paused: true }));
      }
      broadcastControlState(
        remoteControlEnabledRef.current,
        agentConnectedRef.current,
        viewer.clientId
      );
    },
    [broadcastControlState, sendOfferToViewer]
  );

  // ============================================================================
  // 1. 发起屏幕共享（Host 模式，含信令断线自动重连）
  // ============================================================================
  const attachHostWebSocket = useCallback(
    (roomId: string, wsTicket: string, isReconnect = false) => {
      if (pingTimerRef.current !== null) {
        window.clearInterval(pingTimerRef.current);
        pingTimerRef.current = null;
      }

      const ws = new WebSocket(api.screen.getWsUrl(roomId, wsTicket));
      wsRef.current = ws;

      ws.onopen = () => {
        hostReconnectAttemptsRef.current = 0;
        setHostReconnecting(false);
        setMode('host');
        setIsBusy(false);
        if (isReconnect) {
          showToast('✅ 信令通道已自动恢复，房间继续保持');
        } else {
          showToast(`✅ 投屏房间已开启：${roomId}`);
        }
        pingTimerRef.current = window.setInterval(() => {
          if (ws.readyState === WebSocket.OPEN) {
            ws.send(JSON.stringify({ type: 'ping' }));
          }
        }, 20000);
      };

      ws.onmessage = async (event) => {
        try {
          const msg = JSON.parse(event.data);
          if (msg.type === 'viewer_joined' && msg.viewer) {
            const exists = hostPeersRef.current.has(msg.viewer.clientId);
            if (!exists) showToast(`👀 ${msg.viewer.name} 加入了观看`);
            await createHostPeerForViewer(msg.viewer, false);
          } else if (msg.type === 'request_offer' && msg.viewer) {
            // 观看端未收到 Offer 或链路异常，主动强制重协商
            await createHostPeerForViewer(msg.viewer, true);
          } else if (msg.type === 'viewer_left' && msg.clientId) {
            const slot = hostPeersRef.current.get(msg.clientId);
            if (slot) {
              clearHostSlotTimers(slot);
              try {
                slot.dc?.close();
                slot.pc.close();
              } catch {
                // ignore
              }
              hostPeersRef.current.delete(msg.clientId);
              syncViewersState();
            }
          } else if (msg.type === 'answer' && msg.fromClientId && msg.sdp) {
            const slot = hostPeersRef.current.get(msg.fromClientId);
            if (slot) {
              if (slot.offerTimer !== null) {
                window.clearTimeout(slot.offerTimer);
                slot.offerTimer = null;
              }
              await slot.pc.setRemoteDescription(new RTCSessionDescription(msg.sdp));
              for (const cand of slot.pendingIce) {
                await slot.pc.addIceCandidate(new RTCIceCandidate(cand)).catch(() => {});
              }
              slot.pendingIce = [];
            }
          } else if (msg.type === 'ice' && msg.fromClientId && msg.candidate) {
            const slot = hostPeersRef.current.get(msg.fromClientId);
            if (slot) {
              if (slot.pc.remoteDescription) {
                await slot.pc
                  .addIceCandidate(new RTCIceCandidate(msg.candidate))
                  .catch(() => {});
              } else {
                slot.pendingIce.push(msg.candidate);
              }
            }
          }
        } catch (err) {
          console.error('处理共享方信令异常:', err);
        }
      };

      ws.onerror = () => {
        // 交由 onclose 统一执行宽限重连
      };

      ws.onclose = () => {
        if (pingTimerRef.current !== null) {
          window.clearInterval(pingTimerRef.current);
          pingTimerRef.current = null;
        }
        if (hostIntentionalStopRef.current || !hostRoomIdRef.current) {
          return;
        }

        // 15 秒宽限期内自动重连 Host 信令，避免网络毛刺直接炸房
        const nextAttempt = hostReconnectAttemptsRef.current + 1;
        if (nextAttempt <= 5) {
          hostReconnectAttemptsRef.current = nextAttempt;
          setHostReconnecting(true);
          showToast(`信令波动，正在自动重连房间 (${nextAttempt}/5)...`, 2500);
          hostReconnectTimerRef.current = window.setTimeout(async () => {
            if (hostIntentionalStopRef.current || !hostRoomIdRef.current) return;
            try {
              const rec = await api.screen.reconnectHost(hostRoomIdRef.current);
              attachHostWebSocket(rec.roomId, rec.wsTicket, true);
            } catch {
              if (hostReconnectAttemptsRef.current >= 5) {
                setErrorMsg('信令重连超时，屏幕共享已结束，请重新发起');
                cleanupSession(false);
                void fetchRooms(true);
              } else {
                // 触发下一轮退避重试
                ws.onclose?.(new CloseEvent('close'));
              }
            }
          }, nextAttempt * 1500);
        } else {
          setErrorMsg('信令通道连接失败，请确认服务器网络与 Redis 服务正常');
          cleanupSession(false);
          setIsBusy(false);
          void fetchRooms(true);
        }
      };
    },
    [cleanupSession, createHostPeerForViewer, fetchRooms, showToast]
  );

  const handleStartHosting = async () => {
    if (!canCaptureScreen) {
      setErrorMsg('当前设备浏览器不支持发起桌面屏幕采集，请使用电脑端浏览器发起共享。');
      return;
    }

    setErrorMsg(null);
    setIsBusy(true);
    hostIntentionalStopRef.current = false;
    hostReconnectAttemptsRef.current = 0;
    const preset = QUALITY_PRESETS.find((p) => p.key === qualityKey) || QUALITY_PRESETS[0];

    try {
      const stream = await navigator.mediaDevices.getDisplayMedia({
        video: {
          width: { ideal: preset.width },
          height: { ideal: preset.height },
          frameRate: { ideal: preset.fps, max: preset.fps + 2 }
        },
        audio: shareAudio
      });

      localStreamRef.current = stream;

      const videoTrack = stream.getVideoTracks()[0];
      if (videoTrack) {
        videoTrack.onended = () => {
          cleanupSession(true);
          showToast('屏幕共享已停止');
          void fetchRooms(true);
        };
      }

      const iceRes = await api.screen.getIceConfig();
      iceServersRef.current = iceRes.iceServers || [];

      const roomRes = await api.screen.createRoom({
        allow_mode: isGuest ? 'code' : allowMode,
        allowed_user_ids: allowMode === 'users' ? selectedUserIds : [],
        quality_label: `${preset.width === 1920 ? '1080p' : '720p'} · ${preset.fps}fps`
      });

      hostRoomIdRef.current = roomRes.roomId;
      setHostRoomId(roomRes.roomId);

      attachHostWebSocket(roomRes.roomId, roomRes.wsTicket, false);
    } catch (err) {
      cleanupSession(true);
      setIsBusy(false);
      if (err instanceof DOMException && err.name === 'NotAllowedError') {
        showToast('已取消选择共享屏幕');
      } else {
        setErrorMsg(err instanceof Error ? err.message : '启动屏幕共享失败');
      }
    }
  };

  const handleSwitchWindow = async () => {
    if (!canCaptureScreen || !localStreamRef.current) return;
    const preset = QUALITY_PRESETS.find((p) => p.key === qualityKey) || QUALITY_PRESETS[0];
    try {
      const newStream = await navigator.mediaDevices.getDisplayMedia({
        video: {
          width: { ideal: preset.width },
          height: { ideal: preset.height },
          frameRate: { ideal: preset.fps, max: preset.fps + 2 }
        },
        audio: shareAudio
      });

      const newVideoTrack = newStream.getVideoTracks()[0];
      if (!newVideoTrack) return;

      newVideoTrack.enabled = !hostPausedRef.current;
      newVideoTrack.onended = () => {
        cleanupSession(true);
        showToast('屏幕共享已停止');
        void fetchRooms(true);
      };

      for (const slot of hostPeersRef.current.values()) {
        const sender = slot.pc.getSenders().find((s) => s.track?.kind === 'video');
        if (sender) {
          await sender.replaceTrack(newVideoTrack);
        }
      }

      localStreamRef.current.getTracks().forEach((t) => t.stop());
      localStreamRef.current = newStream;
      if (localVideoRef.current) {
        localVideoRef.current.srcObject = newStream;
        localVideoRef.current.play().catch(() => {});
      }
      showToast('已无缝切换共享画面');
    } catch {
      // 用户取消切窗时不中断原有共享
    }
  };

  const handleTogglePause = () => {
    const nextPaused = !hostPaused;
    setHostPaused(nextPaused);
    hostPausedRef.current = nextPaused;

    if (localStreamRef.current) {
      localStreamRef.current.getVideoTracks().forEach((t) => {
        t.enabled = !nextPaused;
      });
    }
    if (wsRef.current?.readyState === WebSocket.OPEN) {
      wsRef.current.send(JSON.stringify({ type: 'host_paused', paused: nextPaused }));
    }
  };

  const handleToggleRemoteControl = () => {
    if (!agentConnected) {
      showToast('请先启动并连接本机键鼠控制代理 (remote_control_agent.py)', 3000);
      return;
    }
    const next = !remoteControlEnabled;
    setRemoteControlEnabled(next);
    remoteControlEnabledRef.current = next;
    if (!next && localAgentWsRef.current?.readyState === WebSocket.OPEN) {
      localAgentWsRef.current.send(JSON.stringify({ t: 'release_all' }));
    }
    broadcastControlState(next, true);
    showToast(next ? '🖱️ 已允许观看方远程键鼠控制' : '已收回远程键鼠控制权限');
  };

  const handleKickViewer = (clientId: string) => {
    if (wsRef.current?.readyState === WebSocket.OPEN) {
      wsRef.current.send(JSON.stringify({ type: 'kick', targetClientId: clientId }));
    }
    const slot = hostPeersRef.current.get(clientId);
    if (slot) {
      clearHostSlotTimers(slot);
      try {
        slot.dc?.close();
        slot.pc.close();
      } catch {
        // ignore
      }
      hostPeersRef.current.delete(clientId);
      syncViewersState();
    }
  };

  // ============================================================================
  // 2. 加入观看共享（Viewer 模式，含 Offer 追发、自动重握手与远控输入转发）
  // ============================================================================
  const requestOfferFromHost = useCallback((reasonLabel?: string) => {
    if (wsRef.current?.readyState === WebSocket.OPEN) {
      wsRef.current.send(JSON.stringify({ type: 'request_offer' }));
      if (reasonLabel) setViewerConnState(reasonLabel);
    }
  }, []);

  const scheduleViewerOfferWatchdog = useCallback(() => {
    if (viewerOfferTimerRef.current !== null) {
      window.clearTimeout(viewerOfferTimerRef.current);
      viewerOfferTimerRef.current = null;
    }
    viewerOfferTimerRef.current = window.setTimeout(() => {
      if (viewerReceivedOfferRef.current) return;
      if (viewerOfferRetriesRef.current < 4 && wsRef.current?.readyState === WebSocket.OPEN) {
        viewerOfferRetriesRef.current += 1;
        requestOfferFromHost(`正在自动重试握手 (${viewerOfferRetriesRef.current}/4)...`);
        scheduleViewerOfferWatchdog();
      } else {
        setViewerConnState('握手超时，请点击右上角“重新握手”');
      }
    }, 3500);
  }, [requestOfferFromHost]);

  const handleJoinRoom = async (roomId: string) => {
    const cleanId = roomId.trim();
    if (!cleanId) {
      setErrorMsg('请输入 6 位房间号');
      return;
    }

    setErrorMsg(null);
    setIsBusy(true);
    viewerReceivedOfferRef.current = false;
    viewerOfferRetriesRef.current = 0;
    viewerReconnectRetriesRef.current = 0;

    try {
      const iceRes = await api.screen.getIceConfig();
      iceServersRef.current = iceRes.iceServers || [];

      const joinRes = await api.screen.joinRoom(cleanId);
      setViewerRoomId(joinRes.roomId);
      setViewerHostInfo({
        name: joinRes.hostName,
        username: joinRes.hostUsername,
        qualityLabel: joinRes.qualityLabel
      });
      setViewerConnState('正在握手建立通道...');

      const pc = new RTCPeerConnection({
        iceServers: iceServersRef.current,
        iceCandidatePoolSize: 4
      });
      viewerPcRef.current = pc;
      viewerPendingIceRef.current = [];

      const ws = new WebSocket(api.screen.getWsUrl(joinRes.roomId, joinRes.wsTicket));
      wsRef.current = ws;

      // 接收 Host 创建的远程控制 DataChannel
      pc.ondatachannel = (event) => {
        if (event.channel.label !== 'remote-control') return;
        const ch = event.channel;
        viewerDcRef.current = ch;
        ch.onopen = () => setViewerDataChannelReady(true);
        ch.onclose = () => {
          if (viewerDcRef.current === ch) viewerDcRef.current = null;
          setViewerDataChannelReady(false);
          setViewerControlActive(false);
        };
      };

      pc.ontrack = (event) => {
        const [stream] = event.streams;
        if (remoteVideoRef.current && stream) {
          remoteVideoRef.current.srcObject = stream;
          remoteVideoRef.current.play().catch(() => {
            if (remoteVideoRef.current) {
              remoteVideoRef.current.muted = true;
              setIsMuted(true);
              remoteVideoRef.current.play().catch(() => {});
            }
          });
        }
      };

      pc.onicecandidate = (event) => {
        if (event.candidate && ws.readyState === WebSocket.OPEN) {
          ws.send(
            JSON.stringify({
              type: 'ice',
              targetClientId: joinRes.hostClientId,
              candidate: event.candidate.toJSON()
            })
          );
        }
      };

      pc.onconnectionstatechange = () => {
        const st = pc.connectionState;
        if (st === 'connected') {
          viewerReconnectRetriesRef.current = 0;
          if (viewerDisconnectTimerRef.current !== null) {
            window.clearTimeout(viewerDisconnectTimerRef.current);
            viewerDisconnectTimerRef.current = null;
          }
          setViewerConnState('实时连接中');
          return;
        }

        if (st === 'disconnected') {
          setViewerConnState('网络波动，尝试自动恢复...');
          if (viewerDisconnectTimerRef.current === null) {
            viewerDisconnectTimerRef.current = window.setTimeout(() => {
              viewerDisconnectTimerRef.current = null;
              if (
                viewerPcRef.current &&
                viewerPcRef.current.connectionState !== 'connected' &&
                viewerReconnectRetriesRef.current < 3
              ) {
                viewerReconnectRetriesRef.current += 1;
                requestOfferFromHost(
                  `正在自动重连通道 (${viewerReconnectRetriesRef.current}/3)...`
                );
              }
            }, 4500);
          }
          return;
        }

        if (st === 'failed') {
          if (viewerReconnectRetriesRef.current < 3) {
            viewerReconnectRetriesRef.current += 1;
            setViewerConnState(
              `通道建连失败，自动重试 (${viewerReconnectRetriesRef.current}/3)...`
            );
            window.setTimeout(() => {
              requestOfferFromHost();
            }, 1000);
          } else {
            setViewerConnState('连接失败，请点击右上角“重新握手”');
          }
          return;
        }

        const map: Record<string, string> = {
          new: '初始化通道',
          connecting: '正在穿透连接...',
          closed: '连接已关闭'
        };
        setViewerConnState(map[st] || st);
      };

      ws.onopen = () => {
        setMode('viewer');
        setIsBusy(false);
        scheduleViewerOfferWatchdog();

        pingTimerRef.current = window.setInterval(() => {
          if (ws.readyState === WebSocket.OPEN) {
            ws.send(JSON.stringify({ type: 'ping' }));
          }
        }, 20000);

        statsTimerRef.current = window.setInterval(async () => {
          if (!viewerPcRef.current) return;
          try {
            const stats = await viewerPcRef.current.getStats();
            let width = 0;
            let height = 0;
            let fps = 0;
            let transport = '连接中';
            type RtcStatRecord = Record<string, unknown> & {
              id?: string;
              type?: string;
              kind?: string;
              frameWidth?: number;
              frameHeight?: number;
              framesPerSecond?: number;
              state?: string;
              nominated?: boolean;
              selected?: boolean;
              localCandidateId?: string;
              remoteCandidateId?: string;
              candidateType?: string;
            };
            const candidates = new Map<string, RtcStatRecord>();
            let selectedPair: RtcStatRecord | null = null;

            stats.forEach((rawReport) => {
              const report = rawReport as RtcStatRecord;
              if (report.type === 'inbound-rtp' && report.kind === 'video') {
                width = Number(report.frameWidth || width);
                height = Number(report.frameHeight || height);
                fps = Math.round(Number(report.framesPerSecond || 0));
              } else if (
                report.type === 'local-candidate' ||
                report.type === 'remote-candidate'
              ) {
                if (report.id) candidates.set(report.id, report);
              } else if (
                report.type === 'candidate-pair' &&
                (report.selected || report.nominated) &&
                report.state === 'succeeded'
              ) {
                selectedPair = report;
              }
            });

            const pair = selectedPair as RtcStatRecord | null;
            if (pair) {
              const localCand = pair.localCandidateId
                ? candidates.get(pair.localCandidateId)
                : undefined;
              const remoteCand = pair.remoteCandidateId
                ? candidates.get(pair.remoteCandidateId)
                : undefined;
              if (
                localCand?.candidateType === 'relay' ||
                remoteCand?.candidateType === 'relay'
              ) {
                transport = 'TURN 中继';
              } else {
                transport = 'P2P 直连';
              }
            }
            setLiveStats({ width, height, fps, transport });
          } catch {
            // ignore
          }
        }, 2000);
      };

      ws.onmessage = async (event) => {
        try {
          const msg = JSON.parse(event.data);
          if (msg.type === 'offer' && msg.sdp && viewerPcRef.current) {
            viewerReceivedOfferRef.current = true;
            if (viewerOfferTimerRef.current !== null) {
              window.clearTimeout(viewerOfferTimerRef.current);
              viewerOfferTimerRef.current = null;
            }
            await viewerPcRef.current.setRemoteDescription(new RTCSessionDescription(msg.sdp));
            for (const cand of viewerPendingIceRef.current) {
              await viewerPcRef.current
                .addIceCandidate(new RTCIceCandidate(cand))
                .catch(() => {});
            }
            viewerPendingIceRef.current = [];
            const answer = await viewerPcRef.current.createAnswer();
            await viewerPcRef.current.setLocalDescription(answer);
            ws.send(
              JSON.stringify({
                type: 'answer',
                targetClientId: msg.fromClientId || joinRes.hostClientId,
                sdp: answer
              })
            );
          } else if (msg.type === 'ice' && msg.candidate && viewerPcRef.current) {
            if (viewerPcRef.current.remoteDescription) {
              await viewerPcRef.current
                .addIceCandidate(new RTCIceCandidate(msg.candidate))
                .catch(() => {});
            } else {
              viewerPendingIceRef.current.push(msg.candidate);
            }
          } else if (msg.type === 'control_state') {
            const allowed = Boolean(msg.enabled && msg.agentConnected);
            setViewerControlAllowed(allowed);
            if (!allowed) {
              setViewerControlActive(false);
            }
          } else if (msg.type === 'host_paused') {
            setRemotePaused(Boolean(msg.paused));
          } else if (msg.type === 'room_closed') {
            cleanupSession(false);
            showToast(msg.reason || '共享方已结束投屏', 3000);
            void fetchRooms(true);
          } else if (msg.type === 'kicked') {
            cleanupSession(false);
            setErrorMsg(msg.reason || '您已被共享方移出房间');
            void fetchRooms(true);
          }
        } catch (err) {
          console.error('处理观看端信令异常:', err);
        }
      };

      ws.onerror = () => {
        setErrorMsg('无法连接屏幕共享信令通道');
        cleanupSession(false);
        setIsBusy(false);
      };
    } catch (err) {
      cleanupSession(false);
      setIsBusy(false);
      setErrorMsg(err instanceof Error ? err.message : '加入房间失败');
    }
  };

  // ============================================================================
  // 3. 观看端远程键鼠控制事件转发（自动扣除 object-contain 黑边，精确归一化）
  // ============================================================================
  const sendControlEvent = useCallback((payload: Record<string, unknown>) => {
    const dc = viewerDcRef.current;
    if (dc && dc.readyState === 'open') {
      dc.send(JSON.stringify(payload));
    }
  }, []);

  const exitViewerRemoteControl = useCallback(() => {
    sendControlEvent({ t: 'release_all' });
    setViewerControlActive(false);
  }, [sendControlEvent]);

  const computeNormalizedCoords = (
    clientX: number,
    clientY: number
  ): { x: number; y: number } | null => {
    const video = remoteVideoRef.current;
    if (!video || !video.videoWidth || !video.videoHeight) return null;
    const rect = video.getBoundingClientRect();
    if (rect.width <= 0 || rect.height <= 0) return null;

    const videoAspect = video.videoWidth / video.videoHeight;
    const elemAspect = rect.width / rect.height;

    let renderW = rect.width;
    let renderH = rect.height;
    let offsetX = 0;
    let offsetY = 0;

    if (elemAspect > videoAspect) {
      renderW = rect.height * videoAspect;
      offsetX = (rect.width - renderW) / 2;
    } else if (elemAspect < videoAspect) {
      renderH = rect.width / videoAspect;
      offsetY = (rect.height - renderH) / 2;
    }

    const relX = (clientX - rect.left - offsetX) / renderW;
    const relY = (clientY - rect.top - offsetY) / renderH;
    if (relX < 0 || relX > 1 || relY < 0 || relY > 1) return null;

    return {
      x: Math.round(relX * 10000) / 10000,
      y: Math.round(relY * 10000) / 10000
    };
  };

  const canSendRemoteInput =
    mode === 'viewer' && viewerControlAllowed && viewerDataChannelReady && viewerControlActive;

  // 窗口失焦时自动释放按键，避免远端 Ctrl / Shift / Alt 卡住
  useEffect(() => {
    if (!canSendRemoteInput) return;
    const onBlur = () => sendControlEvent({ t: 'release_all' });
    window.addEventListener('blur', onBlur);
    return () => window.removeEventListener('blur', onBlur);
  }, [canSendRemoteInput, sendControlEvent]);

  const handleVideoMouseMove = (e: React.MouseEvent<HTMLVideoElement>) => {
    if (!canSendRemoteInput) return;
    const now = performance.now();
    if (now - lastMouseMoveTsRef.current < 28) return;
    lastMouseMoveTsRef.current = now;
    const coords = computeNormalizedCoords(e.clientX, e.clientY);
    if (coords) sendControlEvent({ t: 'move', x: coords.x, y: coords.y });
  };

  const handleVideoMouseDown = (e: React.MouseEvent<HTMLVideoElement>) => {
    if (!canSendRemoteInput) return;
    e.preventDefault();
    viewerStageRef.current?.focus();
    const coords = computeNormalizedCoords(e.clientX, e.clientY);
    if (coords) {
      sendControlEvent({ t: 'down', btn: e.button, x: coords.x, y: coords.y });
    }
  };

  const handleVideoMouseUp = (e: React.MouseEvent<HTMLVideoElement>) => {
    if (!canSendRemoteInput) return;
    e.preventDefault();
    const coords = computeNormalizedCoords(e.clientX, e.clientY);
    if (coords) {
      sendControlEvent({ t: 'up', btn: e.button, x: coords.x, y: coords.y });
    }
  };

  const handleVideoWheel = (e: React.WheelEvent<HTMLVideoElement>) => {
    if (!canSendRemoteInput) return;
    e.preventDefault();
    const now = performance.now();
    if (now - lastWheelTsRef.current < 35) return;
    lastWheelTsRef.current = now;
    const coords = computeNormalizedCoords(e.clientX, e.clientY);
    if (coords) {
      sendControlEvent({
        t: 'wheel',
        dx: Math.round(e.deltaX),
        dy: Math.round(e.deltaY),
        x: coords.x,
        y: coords.y
      });
    }
  };

  const handleStageKeyDown = (e: React.KeyboardEvent<HTMLDivElement>) => {
    if (!canSendRemoteInput) return;
    if (e.ctrlKey && e.shiftKey && e.code === 'Escape') {
      e.preventDefault();
      exitViewerRemoteControl();
      showToast('已退出远程控制模式');
      return;
    }
    e.preventDefault();
    e.stopPropagation();
    sendControlEvent({ t: 'key', action: 'down', code: e.code, key: e.key });
  };

  const handleStageKeyUp = (e: React.KeyboardEvent<HTMLDivElement>) => {
    if (!canSendRemoteInput) return;
    e.preventDefault();
    e.stopPropagation();
    sendControlEvent({ t: 'key', action: 'up', code: e.code, key: e.key });
  };

  const handleToggleFullscreen = () => {
    if (!viewerStageRef.current) return;
    if (!document.fullscreenElement) {
      viewerStageRef.current.requestFullscreen?.().catch(() => {});
    } else {
      document.exitFullscreen?.().catch(() => {});
    }
  };

  const handleTakeScreenshot = () => {
    const video = remoteVideoRef.current;
    if (!video || !video.videoWidth || !video.videoHeight) return;
    const canvas = document.createElement('canvas');
    canvas.width = video.videoWidth;
    canvas.height = video.videoHeight;
    const ctx = canvas.getContext('2d');
    if (!ctx) return;
    ctx.drawImage(video, 0, 0, canvas.width, canvas.height);
    const dataUrl = canvas.toDataURL('image/png');
    const a = document.createElement('a');
    a.href = dataUrl;
    a.download = `DCM投屏截图_${viewerRoomId}_${Date.now()}.png`;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    showToast('📸 已保存当前画面截图');
  };

  const handleCopyRoomCode = () => {
    if (!hostRoomId) return;
    navigator.clipboard.writeText(hostRoomId);
    setCopiedRoomCode(true);
    setTimeout(() => setCopiedRoomCode(false), 1600);
  };

  return (
    <div className="h-full w-full bg-[#1e2128] text-gray-200 p-3 md:p-6 pb-16 md:pb-6 flex flex-col overflow-hidden select-none relative">
      {/* 顶部居中悬浮提示 Toast（不挤压页面高度） */}
      {statusToast && (
        <div
          style={{
            backgroundColor: 'var(--bg-surface)',
            borderColor: 'rgba(16, 185, 129, 0.5)',
            color: 'var(--text-primary)'
          }}
          className="fixed top-4 left-1/2 -translate-x-1/2 z-[70] max-w-[90vw] px-3.5 py-2 rounded-xl border shadow-2xl flex items-center gap-2 text-xs font-medium backdrop-blur-sm"
        >
          <span className="text-emerald-400 shrink-0">●</span>
          <span className="truncate">{statusToast}</span>
        </div>
      )}

      {/* 顶部标题栏 */}
      <header className="flex flex-wrap items-center justify-between gap-3 mb-4 shrink-0">
        <div className="flex items-center gap-2.5">
          <MonitorPlay size={22} className="text-blue-400" />
          <div>
            <h1 className="text-lg md:text-2xl font-bold text-blue-400 leading-tight">
              实时屏幕共享
            </h1>
            <p className="text-[11px] text-gray-400">
              支持跨账号协作、同账号多设备互投、自动握手重连、TURN 穿透及本地代理键鼠远控
            </p>
          </div>
        </div>

        <div className="flex items-center gap-2">
          {mode === 'idle' && !isGuest && (
            <button
              onClick={() => void fetchRooms(false)}
              className="flex items-center gap-1.5 text-xs bg-[#2a2d35] hover:bg-[#323640] border border-gray-700 px-3 py-2 rounded-xl text-gray-300 transition-colors"
            >
              <RefreshCw
                size={13}
                className={isLoadingRooms ? 'animate-spin text-blue-400' : 'text-blue-400'}
              />
              <span>刷新会话</span>
            </button>
          )}
        </div>
      </header>

      {/* 错误提示横幅 */}
      {errorMsg && (
        <div className="mb-4 px-4 py-2.5 bg-red-950/40 border border-red-800/60 rounded-xl flex items-center justify-between text-xs text-red-400 shrink-0">
          <span className="flex items-center gap-2">
            <AlertCircle size={15} className="shrink-0" />
            <span>{errorMsg}</span>
          </span>
          <button onClick={() => setErrorMsg(null)} className="hover:underline ml-3 shrink-0">
            关闭
          </button>
        </div>
      )}

      {/* ====================================================================
          视图 A：大厅模式
          ==================================================================== */}
      {mode === 'idle' && (
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-5 flex-1 overflow-y-auto pr-1">
          {/* 左卡：发起屏幕共享 */}
          <div className="bg-[#2a2d35] border border-gray-700/60 rounded-2xl p-5 flex flex-col justify-between shadow-lg">
            <div className="space-y-4">
              <div className="flex items-center justify-between border-b border-gray-700 pb-3">
                <h2 className="text-base font-bold text-gray-100 flex items-center gap-2">
                  <Radio size={18} className="text-blue-400" />
                  <span>发起屏幕共享</span>
                </h2>
                {!canCaptureScreen && (
                  <span className="text-[11px] bg-yellow-950/40 text-yellow-300 border border-yellow-600/50 px-2 py-0.5 rounded-lg flex items-center gap-1">
                    <Smartphone size={12} /> 移动端仅支持观看
                  </span>
                )}
              </div>

              <div>
                <div className="text-xs font-semibold text-gray-300 mb-2">
                  1. 选择画质与带宽档位
                </div>
                <div className="grid grid-cols-1 sm:grid-cols-3 gap-2">
                  {QUALITY_PRESETS.map((p) => (
                    <button
                      key={p.key}
                      type="button"
                      onClick={() => setQualityKey(p.key)}
                      className={`p-3 rounded-xl border text-left transition-all ${
                        qualityKey === p.key
                          ? 'bg-blue-600/20 border-blue-500/60 text-blue-300 shadow'
                          : 'bg-[#1e2128] border-gray-700 text-gray-300 hover:bg-[#323640]'
                      }`}
                    >
                      <div className="text-xs font-bold">{p.label}</div>
                      <div className="text-[10px] text-gray-400 mt-1">{p.desc}</div>
                    </button>
                  ))}
                </div>
              </div>

              <label className="flex items-center gap-2.5 p-3 rounded-xl bg-[#1e2128] border border-gray-700/80 cursor-pointer text-xs">
                <input
                  type="checkbox"
                  checked={shareAudio}
                  onChange={(e) => setShareAudio(e.target.checked)}
                />
                <span className="text-gray-200 font-medium">同步共享系统/标签页音频</span>
                <span className="text-[11px] text-gray-500">（需浏览器弹窗勾选“共享音频”）</span>
              </label>

              <div>
                <div className="text-xs font-semibold text-gray-300 mb-2">2. 设置谁可以观看</div>
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-2 mb-3">
                  <button
                    type="button"
                    onClick={() => setAllowMode('code')}
                    className={`p-3 rounded-xl border text-left transition-all ${
                      allowMode === 'code'
                        ? 'bg-green-950/30 border-green-500/60 text-green-300'
                        : 'bg-[#1e2128] border-gray-700 text-gray-400 hover:bg-[#323640]'
                    }`}
                  >
                    <div className="flex items-center gap-1.5 text-xs font-bold">
                      <Globe size={14} /> 凭 6 位房间码加入
                    </div>
                    <div className="text-[10px] text-gray-400 mt-1">
                      支持任意成员、同账号多设备及访客凭房间号观看
                    </div>
                  </button>

                  {!isGuest && (
                    <button
                      type="button"
                      onClick={() => setAllowMode('users')}
                      className={`p-3 rounded-xl border text-left transition-all ${
                        allowMode === 'users'
                          ? 'bg-blue-600/20 border-blue-500/60 text-blue-300'
                          : 'bg-[#1e2128] border-gray-700 text-gray-400 hover:bg-[#323640]'
                      }`}
                    >
                      <div className="flex items-center gap-1.5 text-xs font-bold">
                        <Lock size={14} /> 仅指定账号 / 本人设备
                      </div>
                      <div className="text-[10px] text-gray-400 mt-1">
                        仅允许本人其他设备及下方勾选的成员一键加入
                      </div>
                    </button>
                  )}
                </div>

                {!isGuest && (
                  <div className="bg-[#1e2128] border border-gray-700/80 rounded-xl p-3">
                    <div className="flex items-center justify-between text-[11px] text-gray-400 mb-2">
                      <span>
                        {allowMode === 'users'
                          ? '选择允许观看的成员（不选则仅限自己另一台设备）：'
                          : '可选邀请成员（勾选后对方大厅将直接显示一键加入入口）：'}
                      </span>
                      {selectedUserIds.length > 0 && (
                        <button
                          type="button"
                          onClick={() => setSelectedUserIds([])}
                          className="text-red-400 hover:underline"
                        >
                          清空
                        </button>
                      )}
                    </div>
                    <div className="flex flex-wrap gap-1.5 max-h-28 overflow-y-auto">
                      {shareableUsers
                        .filter((u) => u.id !== currentUser?.id)
                        .map((u) => {
                          const active = selectedUserIds.includes(u.id);
                          return (
                            <button
                              key={u.id}
                              type="button"
                              onClick={() =>
                                setSelectedUserIds((prev) =>
                                  prev.includes(u.id)
                                    ? prev.filter((id) => id !== u.id)
                                    : [...prev, u.id]
                                )
                              }
                              className={`px-2.5 py-1 rounded-lg text-xs border transition-colors ${
                                active
                                  ? 'bg-blue-600/25 border-blue-500/60 text-blue-300 font-medium'
                                  : 'bg-[#252830] border-gray-700 text-gray-400 hover:text-gray-200'
                              }`}
                            >
                              {active ? '✓ ' : '+ '}
                              {u.name} (@{u.username})
                            </button>
                          );
                        })}
                      {shareableUsers.filter((u) => u.id !== currentUser?.id).length === 0 && (
                        <span className="text-[11px] text-gray-500">
                          暂无其他成员，可直接用于本账号多设备间实时投屏
                        </span>
                      )}
                    </div>
                  </div>
                )}
              </div>
            </div>

            <button
              type="button"
              disabled={!canCaptureScreen || isBusy}
              onClick={() => void handleStartHosting()}
              className="mt-5 w-full flex items-center justify-center gap-2 bg-blue-600 hover:bg-blue-700 disabled:bg-gray-700 disabled:cursor-not-allowed text-white font-semibold py-3 rounded-xl text-sm transition-colors shadow-lg shadow-blue-600/20"
            >
              <MonitorPlay size={17} />
              <span>{isBusy ? '正在初始化投屏房间...' : '开始共享我的屏幕'}</span>
            </button>
          </div>

          {/* 右卡：观看屏幕共享 */}
          <div className="bg-[#2a2d35] border border-gray-700/60 rounded-2xl p-5 flex flex-col gap-4 shadow-lg">
            <div className="border-b border-gray-700 pb-3">
              <h2 className="text-base font-bold text-gray-100 flex items-center gap-2">
                <Users size={18} className="text-emerald-400" />
                <span>加入观看屏幕</span>
              </h2>
            </div>

            <div className="bg-[#1e2128] border border-gray-700/80 rounded-xl p-4">
              <div className="text-xs font-semibold text-gray-300 mb-2">
                输入 6 位房间号加入观看
              </div>
              <div className="flex items-center gap-2">
                <input
                  type="text"
                  maxLength={6}
                  value={joinCodeInput}
                  onChange={(e) => setJoinCodeInput(e.target.value.replace(/\D/g, ''))}
                  onKeyDown={(e) => e.key === 'Enter' && void handleJoinRoom(joinCodeInput)}
                  placeholder="例如：482910"
                  className="flex-1 bg-[#16181d] border border-gray-700 rounded-xl px-3.5 py-2.5 text-sm font-mono tracking-widest text-gray-100 focus:outline-none focus:border-blue-500"
                />
                <button
                  type="button"
                  disabled={isBusy || joinCodeInput.length < 6}
                  onClick={() => void handleJoinRoom(joinCodeInput)}
                  className="px-5 py-2.5 bg-emerald-600 hover:bg-emerald-700 disabled:bg-gray-700 disabled:cursor-not-allowed text-white rounded-xl text-xs font-semibold transition-colors shrink-0"
                >
                  {isBusy ? '连接中...' : '加入观看'}
                </button>
              </div>
            </div>

            <div className="flex-1 flex flex-col min-h-[200px]">
              <div className="flex items-center justify-between text-xs font-semibold text-gray-300 mb-2">
                <span>可一键加入的活跃共享</span>
                {!isGuest && (
                  <span className="text-[11px] text-gray-500 font-normal">每 4 秒自动发现</span>
                )}
              </div>

              {isGuest ? (
                <div className="flex-1 bg-[#1e2128] border border-gray-800 rounded-xl p-6 flex flex-col items-center justify-center text-center text-xs text-gray-400 gap-2">
                  <Lock size={22} className="text-gray-500" />
                  <p>当前为访客模式，请输入共享方提供的 6 位房间号直接观看。</p>
                </div>
              ) : isLoadingRooms && !hasLoadedRooms && activeRooms.length === 0 ? (
                <div className="flex-1 bg-[#1e2128] border border-gray-800 rounded-xl flex items-center justify-center">
                  <ViewStatePanel
                    status="loading"
                    compact
                    title="正在发现活跃共享..."
                    message="检索本账号其他设备及邀请您的在线房间"
                  />
                </div>
              ) : roomsError && activeRooms.length === 0 ? (
                <div className="flex-1 bg-[#1e2128] border border-gray-800 rounded-xl flex items-center justify-center">
                  <ViewStatePanel
                    status="error"
                    compact
                    title="活跃会话加载失败"
                    message={roomsError}
                    onRetry={() => void fetchRooms(false)}
                  />
                </div>
              ) : activeRooms.length === 0 ? (
                <div className="flex-1 bg-[#1e2128] border border-gray-800 rounded-xl p-6 flex flex-col items-center justify-center text-center text-xs text-gray-500 gap-1.5">
                  <MonitorPlay size={24} className="text-gray-600 mb-1" />
                  <p>当前暂无共享给您的活跃会话</p>
                  <p className="text-[11px]">
                    同一账号在另一台电脑开启投屏后，这里会自动出现一键观看入口
                  </p>
                </div>
              ) : (
                <div className="space-y-2.5 overflow-y-auto max-h-72 pr-1">
                  {activeRooms.map((room) => (
                    <div
                      key={room.roomId}
                      className="p-3.5 bg-[#1e2128] border border-gray-700/80 hover:border-blue-500/50 rounded-xl flex items-center justify-between gap-3 transition-all"
                    >
                      <div className="min-w-0">
                        <div className="flex items-center gap-2 flex-wrap">
                          <span className="text-xs font-bold text-gray-100">
                            {room.isSelfDevice
                              ? '我的另一台设备'
                              : `${room.hostName} (@${room.hostUsername})`}
                          </span>
                          <span className="text-[10px] font-mono bg-blue-600/20 text-blue-300 border border-blue-500/40 px-1.5 py-0.5 rounded">
                            房间 #{room.roomId}
                          </span>
                          {room.qualityLabel && (
                            <span className="text-[10px] text-gray-400">{room.qualityLabel}</span>
                          )}
                        </div>
                        <div className="text-[10px] text-gray-500 mt-1">
                          开始于 {room.createdAt} · 当前 {room.viewerCount} 人观看
                        </div>
                      </div>

                      <button
                        type="button"
                        disabled={isBusy}
                        onClick={() => void handleJoinRoom(room.roomId)}
                        className="px-3.5 py-2 bg-blue-600 hover:bg-blue-700 text-white text-xs font-medium rounded-xl transition-colors shrink-0 shadow"
                      >
                        加入观看
                      </button>
                    </div>
                  ))}
                </div>
              )}
            </div>
          </div>
        </div>
      )}

      {/* ====================================================================
          视图 B：共享方实时控制工作台（Host 模式 + 本地远控代理开关）
          ==================================================================== */}
      {mode === 'host' && (
        <div className="flex-1 flex flex-col gap-3 overflow-hidden">
          {/* 顶部红色呼吸控制条 */}
          <div className="bg-[#252830] border border-red-500/40 rounded-2xl px-4 py-3 flex flex-wrap items-center justify-between gap-3 shrink-0">
            <div className="flex items-center gap-3 flex-wrap">
              <span className="flex items-center gap-2 text-xs font-bold text-red-400">
                <span className="w-2.5 h-2.5 rounded-full bg-red-500 animate-ping" />
                <span>
                  {hostReconnecting
                    ? '信令自动重连中...'
                    : hostPaused
                      ? '画面已暂停'
                      : '正在共享屏幕'}
                </span>
              </span>

              <div className="flex items-center gap-1.5 bg-[#1a1c23] border border-gray-700 px-3 py-1 rounded-xl">
                <span className="text-[11px] text-gray-400">房间号:</span>
                <span className="text-sm font-mono font-bold text-blue-400 tracking-widest">
                  {hostRoomId}
                </span>
                <button
                  type="button"
                  onClick={handleCopyRoomCode}
                  className="ml-1 text-gray-400 hover:text-white"
                  title="复制房间号"
                >
                  {copiedRoomCode ? (
                    <Check size={14} className="text-green-400" />
                  ) : (
                    <Copy size={14} />
                  )}
                </button>
              </div>

              <span className="text-xs text-gray-400">在线观看：{viewers.length} 人</span>
            </div>

            <div className="flex items-center gap-2 flex-wrap">
              <button
                type="button"
                onClick={handleToggleRemoteControl}
                className={`flex items-center gap-1.5 text-xs px-3 py-2 rounded-xl border transition-colors ${
                  remoteControlEnabled
                    ? 'bg-amber-500/20 border-amber-400/70 text-amber-300 font-semibold'
                    : agentConnected
                      ? 'bg-[#1a1c23] hover:bg-[#323640] border-gray-700 text-gray-200'
                      : 'bg-[#1a1c23] border-gray-800 text-gray-500 hover:text-gray-300'
                }`}
                title="开启前需先在右侧连接本机 remote_control_agent.py 代理"
              >
                <MousePointer2 size={14} />
                <span>{remoteControlEnabled ? '远控已开启（点击收回）' : '允许远程控屏'}</span>
              </button>

              <button
                type="button"
                onClick={() => void handleSwitchWindow()}
                className="flex items-center gap-1.5 text-xs bg-[#1a1c23] hover:bg-[#323640] border border-gray-700 text-gray-200 px-3 py-2 rounded-xl transition-colors"
              >
                <ArrowLeftRight size={14} className="text-blue-400" />
                <span>切换共享窗口</span>
              </button>

              <button
                type="button"
                onClick={handleTogglePause}
                className={`flex items-center gap-1.5 text-xs px-3 py-2 rounded-xl border transition-colors ${
                  hostPaused
                    ? 'bg-emerald-600/20 border-emerald-500/50 text-emerald-300'
                    : 'bg-yellow-950/40 border-yellow-600/50 text-yellow-300'
                }`}
              >
                {hostPaused ? <Play size={14} /> : <Pause size={14} />}
                <span>{hostPaused ? '恢复画面' : '暂停画面'}</span>
              </button>

              <button
                type="button"
                onClick={() => {
                  cleanupSession(true);
                  showToast('已停止屏幕共享');
                  void fetchRooms(true);
                }}
                className="flex items-center gap-1.5 text-xs bg-red-600 hover:bg-red-700 text-white font-medium px-3.5 py-2 rounded-xl transition-colors shadow"
              >
                <Square size={13} />
                <span>停止共享</span>
              </button>
            </div>
          </div>

          {/* 下方：本地画面预览 + 右侧观看者与本地远控代理面板 */}
          <div className="flex-1 grid grid-cols-1 lg:grid-cols-4 gap-4 overflow-hidden">
            <div className="lg:col-span-3 bg-[#111318] border border-gray-800 rounded-2xl overflow-hidden flex items-center justify-center relative">
              <video
                ref={localVideoRef}
                autoPlay
                muted
                playsInline
                className="max-w-full max-h-full object-contain"
              />
              {hostPaused && (
                <div className="absolute inset-0 bg-black/70 flex flex-col items-center justify-center text-gray-200 gap-2">
                  <Pause size={36} className="text-yellow-400" />
                  <p className="text-sm font-semibold">
                    共享画面已暂停，观看端当前不可见最新内容
                  </p>
                </div>
              )}
            </div>

            <div className="bg-[#2a2d35] border border-gray-700/60 rounded-2xl p-4 flex flex-col gap-4 overflow-hidden">
              {/* 方案 A：本机键鼠控制代理连接卡片 */}
              <div className="bg-[#1e2128] border border-gray-700/80 rounded-xl p-3 space-y-2.5 shrink-0">
                <div className="flex items-center justify-between gap-2">
                  <span className="text-xs font-bold text-gray-200 flex items-center gap-1.5">
                    {agentConnected ? (
                      <PlugZap size={14} className="text-emerald-400" />
                    ) : (
                      <Plug size={14} className="text-gray-400" />
                    )}
                    <span>本机远控代理</span>
                  </span>
                  <span
                    className={`text-[10px] px-1.5 py-0.5 rounded-full border ${
                      agentConnected
                        ? 'bg-emerald-950/50 text-emerald-300 border-emerald-500/40'
                        : 'bg-gray-800 text-gray-400 border-gray-700'
                    }`}
                  >
                    {agentConnected ? '已连接' : '未连接'}
                  </span>
                </div>

                {!agentConnected ? (
                  <>
                    <div className="grid grid-cols-3 gap-1.5">
                      <input
                        type="text"
                        value={agentPort}
                        onChange={(e) => setAgentPort(e.target.value.replace(/\D/g, ''))}
                        placeholder="端口"
                        className="col-span-1 bg-[#14161b] border border-gray-700 rounded-lg px-2 py-1 text-[11px] font-mono text-gray-200 focus:outline-none focus:border-blue-500"
                        title="本地代理端口，默认 19876"
                      />
                      <input
                        type="password"
                        value={agentToken}
                        onChange={(e) => setAgentToken(e.target.value)}
                        placeholder="配对口令"
                        className="col-span-2 bg-[#14161b] border border-gray-700 rounded-lg px-2 py-1 text-[11px] font-mono text-gray-200 focus:outline-none focus:border-blue-500"
                        title="与本机 remote_control_agent.py 保持一致的口令"
                      />
                    </div>
                    <button
                      type="button"
                      disabled={agentConnecting}
                      onClick={connectLocalAgent}
                      className="w-full py-1.5 rounded-lg bg-blue-600/20 hover:bg-blue-600/35 border border-blue-500/40 text-blue-300 text-[11px] font-medium transition-colors disabled:opacity-50"
                    >
                      {agentConnecting ? '连接本机代理中...' : '连接本机键鼠代理'}
                    </button>
                  </>
                ) : (
                  <div className="space-y-2">
                    <div className="text-[10px] text-gray-400 leading-relaxed flex items-start gap-1">
                      <ShieldAlert size={12} className="text-amber-400 shrink-0 mt-0.5" />
                      <span>
                        建议共享<strong>整个屏幕</strong>以保证鼠标坐标精准对齐；按{' '}
                        <span className="font-mono text-amber-300">Ctrl+Alt+Shift+Q</span> 可紧急急停。
                      </span>
                    </div>
                    <button
                      type="button"
                      onClick={() => disconnectLocalAgent(false)}
                      className="w-full py-1.5 rounded-lg bg-rose-600/15 hover:bg-rose-600/25 border border-rose-500/35 text-rose-300 text-[11px] transition-colors"
                    >
                      断开本地代理
                    </button>
                  </div>
                )}
              </div>

              {/* 在线观看者列表 */}
              <div className="flex-1 flex flex-col min-h-0 overflow-hidden">
                <h3 className="text-xs font-bold text-gray-200 border-b border-gray-700 pb-2 mb-2.5 flex items-center justify-between shrink-0">
                  <span>当前观看成员 ({viewers.length})</span>
                  <span className="text-[10px] font-normal text-gray-400">支持多端同时观看</span>
                </h3>
                <div className="flex-1 overflow-y-auto space-y-2">
                  {viewers.length === 0 ? (
                    <div className="text-center text-xs text-gray-500 py-8 leading-relaxed">
                      等待对方加入...
                      <br />
                      请将房间号{' '}
                      <span className="text-blue-400 font-mono font-bold">{hostRoomId}</span> 发给对方
                    </div>
                  ) : (
                    viewers.map((v) => (
                      <div
                        key={v.clientId}
                        className="p-2.5 bg-[#1e2128] border border-gray-700/80 rounded-xl flex items-center justify-between gap-2 text-xs"
                      >
                        <div className="min-w-0">
                          <div className="font-semibold text-gray-200 truncate">
                            {v.name} {v.role === 'guest' ? '(访客)' : `(@${v.username})`}
                          </div>
                          <div className="text-[10px] text-gray-400 mt-0.5">
                            {v.connState} · {v.joinedAt} 加入
                          </div>
                        </div>
                        <button
                          type="button"
                          onClick={() => handleKickViewer(v.clientId)}
                          className="p-1.5 text-gray-400 hover:text-red-400 rounded-lg hover:bg-red-950/30 shrink-0"
                          title="移出该观看者"
                        >
                          <UserX size={14} />
                        </button>
                      </div>
                    ))
                  )}
                </div>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* ====================================================================
          视图 C：观看方实时画布（Viewer 模式 + 远程键鼠控制）
          ==================================================================== */}
      {mode === 'viewer' && (
        <div
          ref={viewerStageRef}
          tabIndex={0}
          onKeyDown={handleStageKeyDown}
          onKeyUp={handleStageKeyUp}
          className="flex-1 flex flex-col bg-[#111318] border border-gray-800 rounded-2xl overflow-hidden focus:outline-none"
        >
          {/* 顶部观看控制工具栏 */}
          <div className="px-4 py-2.5 bg-[#1c2029] border-b border-gray-800 flex flex-wrap items-center justify-between gap-2 shrink-0">
            <div className="flex items-center gap-2.5 flex-wrap text-xs">
              <span className="font-bold text-gray-100">
                正在观看：{viewerHostInfo?.name || '共享屏幕'}
              </span>
              <span className="font-mono text-[11px] bg-blue-600/20 text-blue-300 border border-blue-500/40 px-2 py-0.5 rounded">
                #{viewerRoomId}
              </span>
              <span className="text-[11px] text-gray-400">{viewerConnState}</span>
            </div>

            <div className="flex items-center gap-1.5 flex-wrap">
              {/* 实时连接质量胶囊 */}
              <span className="hidden sm:flex items-center gap-1.5 text-[11px] bg-[#14161b] border border-gray-700 px-2.5 py-1 rounded-lg text-gray-300 font-mono">
                <Wifi
                  size={12}
                  className={
                    liveStats.transport === 'P2P 直连' ? 'text-green-400' : 'text-blue-400'
                  }
                />
                <span>{liveStats.transport}</span>
                {liveStats.width > 0 && (
                  <span>
                    · {liveStats.width}×{liveStats.height} · {liveStats.fps}fps
                  </span>
                )}
              </span>

              {/* 方案 A：远程控屏开关（仅当共享方开启授权且 DataChannel 就绪时可用） */}
              {viewerControlAllowed && (
                <button
                  type="button"
                  disabled={!viewerDataChannelReady}
                  onClick={() => {
                    if (viewerControlActive) {
                      exitViewerRemoteControl();
                    } else {
                      setViewerControlActive(true);
                      viewerStageRef.current?.focus();
                      showToast('🖱️ 远程控制已激活，按 Ctrl+Shift+Esc 可随时退出', 3000);
                    }
                  }}
                  className={`flex items-center gap-1 text-xs px-2.5 py-1.5 rounded-lg border transition-colors disabled:opacity-40 ${
                    viewerControlActive
                      ? 'bg-amber-500/25 border-amber-400 text-amber-200 font-semibold'
                      : 'bg-emerald-600/20 hover:bg-emerald-600/35 border-emerald-500/50 text-emerald-300'
                  }`}
                  title="切换鼠标键盘远程控制对方电脑"
                >
                  <MousePointer2 size={13} />
                  <span>{viewerControlActive ? '退出远控' : '开启远控'}</span>
                </button>
              )}

              {/* 手动重新握手按钮 */}
              <button
                type="button"
                onClick={() => {
                  viewerReceivedOfferRef.current = false;
                  viewerOfferRetriesRef.current = 0;
                  requestOfferFromHost('正在重新握手建连...');
                  scheduleViewerOfferWatchdog();
                }}
                className="flex items-center gap-1 text-xs px-2.5 py-1.5 rounded-lg bg-[#252830] hover:bg-gray-700 border border-gray-700 text-gray-200"
                title="画面卡顿或建连异常时一键触发重新握手"
              >
                <RefreshCw size={13} className="text-blue-400" />
                <span className="hidden md:inline">重新握手</span>
              </button>

              <button
                type="button"
                onClick={() => {
                  const next = !isMuted;
                  setIsMuted(next);
                  if (remoteVideoRef.current) remoteVideoRef.current.muted = next;
                }}
                className="p-1.5 rounded-lg bg-[#252830] hover:bg-gray-700 border border-gray-700 text-gray-200"
                title={isMuted ? '开启声音' : '静音'}
              >
                {isMuted ? (
                  <VolumeX size={14} className="text-gray-400" />
                ) : (
                  <Volume2 size={14} className="text-green-400" />
                )}
              </button>

              <button
                type="button"
                onClick={() => setZoomMode((prev) => (prev === 'fit' ? 'actual' : 'fit'))}
                className="flex items-center gap-1 text-xs px-2.5 py-1.5 rounded-lg bg-[#252830] hover:bg-gray-700 border border-gray-700 text-gray-200"
                title="切换自适应窗口 / 1:1 原始像素查看代码细节"
              >
                {zoomMode === 'fit' ? <ZoomIn size={13} /> : <ZoomOut size={13} />}
                <span>{zoomMode === 'fit' ? '1:1 原尺寸' : '适应窗口'}</span>
              </button>

              <button
                type="button"
                onClick={handleTakeScreenshot}
                className="flex items-center gap-1 text-xs px-2.5 py-1.5 rounded-lg bg-[#252830] hover:bg-gray-700 border border-gray-700 text-gray-200"
                title="保存当前投屏画面为 PNG 图片"
              >
                <Camera size={13} className="text-emerald-400" />
                <span className="hidden sm:inline">截屏</span>
              </button>

              <button
                type="button"
                onClick={handleToggleFullscreen}
                className="flex items-center gap-1 text-xs px-2.5 py-1.5 rounded-lg bg-[#252830] hover:bg-gray-700 border border-gray-700 text-gray-200"
                title="全屏 / 退出全屏"
              >
                {isFullscreen ? <Minimize2 size={13} /> : <Maximize2 size={13} />}
                <span className="hidden sm:inline">{isFullscreen ? '退出全屏' : '全屏'}</span>
              </button>

              <button
                type="button"
                onClick={() => {
                  cleanupSession(false);
                  void fetchRooms(true);
                }}
                className="flex items-center gap-1 text-xs px-3 py-1.5 rounded-lg bg-red-600 hover:bg-red-700 text-white font-medium"
              >
                <LogOut size={13} />
                <span>退出观看</span>
              </button>
            </div>
          </div>

          {/* 远控激活提示条 */}
          {canSendRemoteInput && (
            <div className="px-4 py-1.5 bg-amber-950/60 border-b border-amber-500/40 flex items-center justify-between text-[11px] text-amber-200 shrink-0">
              <span>
                🖱️ 远程键鼠控制已激活：直接在画面上移动、点击、滚轮或打字即可控制对方电脑
              </span>
              <span className="font-mono text-amber-300 hidden sm:inline">
                按 Ctrl+Shift+Esc 退出控屏
              </span>
            </div>
          )}

          {/* 视频主显示画布 */}
          <div
            className={`flex-1 relative bg-[#0c0e12] ${
              zoomMode === 'actual'
                ? 'overflow-auto'
                : 'overflow-hidden flex items-center justify-center'
            }`}
          >
            <video
              ref={remoteVideoRef}
              autoPlay
              playsInline
              muted={isMuted}
              onContextMenu={(e) => {
                if (canSendRemoteInput) e.preventDefault();
              }}
              onMouseMove={handleVideoMouseMove}
              onMouseDown={handleVideoMouseDown}
              onMouseUp={handleVideoMouseUp}
              onWheel={handleVideoWheel}
              className={`${
                zoomMode === 'actual'
                  ? 'max-w-none block'
                  : 'max-w-full max-h-full object-contain'
              } ${canSendRemoteInput ? 'cursor-crosshair' : ''}`}
            />

            {remotePaused && (
              <div className="absolute inset-0 bg-black/75 flex flex-col items-center justify-center text-gray-200 gap-2">
                <Pause size={36} className="text-yellow-400" />
                <p className="text-sm font-semibold">共享方已暂时暂停画面</p>
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
