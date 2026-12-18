export const DESKTOP_NOTIFY_KEY = 'rpa_desktop_notify_enabled';
export const NOTIFY_SOUND_KEY = 'rpa_notify_sound_enabled';

export type DesktopNotifyPermission = 'granted' | 'denied' | 'default' | 'unsupported';

export function getDesktopNotifyPermission(): DesktopNotifyPermission {
  if (typeof window === 'undefined' || typeof Notification === 'undefined') {
    return 'unsupported';
  }
  return Notification.permission;
}

export function getDesktopNotifyEnabled(): boolean {
  try {
    return localStorage.getItem(DESKTOP_NOTIFY_KEY) === 'true';
  } catch {
    return false;
  }
}

export function setDesktopNotifyEnabled(enabled: boolean): void {
  try {
    localStorage.setItem(DESKTOP_NOTIFY_KEY, enabled ? 'true' : 'false');
  } catch {
    // ignore storage error
  }
}

export function getNotifySoundEnabled(): boolean {
  try {
    const raw = localStorage.getItem(NOTIFY_SOUND_KEY);
    return raw === null ? true : raw === 'true';
  } catch {
    return true;
  }
}

export function setNotifySoundEnabled(enabled: boolean): void {
  try {
    localStorage.setItem(NOTIFY_SOUND_KEY, enabled ? 'true' : 'false');
  } catch {
    // ignore storage error
  }
}

export async function requestDesktopNotifyPermission(): Promise<DesktopNotifyPermission> {
  if (typeof window === 'undefined' || typeof Notification === 'undefined') {
    return 'unsupported';
  }
  if (Notification.permission === 'granted' || Notification.permission === 'denied') {
    return Notification.permission;
  }
  try {
    const result = await Notification.requestPermission();
    return result;
  } catch {
    return Notification.permission;
  }
}

export function playNotificationChime(kind: 'success' | 'error' | 'info' = 'success'): void {
  if (typeof window === 'undefined') return;
  try {
    const AudioCtx =
      window.AudioContext ||
      (window as unknown as { webkitAudioContext?: typeof AudioContext }).webkitAudioContext;
    if (!AudioCtx) return;

    const ctx = new AudioCtx();
    const notes: number[] =
      kind === 'success'
        ? [523.25, 659.25, 783.99] // C5 -> E5 -> G5
        : kind === 'error'
          ? [440.0, 329.63] // A4 -> E4
          : [659.25, 880.0]; // E5 -> A5

    const startAt = ctx.currentTime + 0.02;
    notes.forEach((freq, idx) => {
      const osc = ctx.createOscillator();
      const gain = ctx.createGain();
      const t0 = startAt + idx * 0.11;
      const dur = idx === notes.length - 1 ? 0.22 : 0.12;

      osc.type = 'sine';
      osc.frequency.setValueAtTime(freq, t0);

      gain.gain.setValueAtTime(0.001, t0);
      gain.gain.exponentialRampToValueAtTime(0.14, t0 + 0.015);
      gain.gain.exponentialRampToValueAtTime(0.001, t0 + dur);

      osc.connect(gain);
      gain.connect(ctx.destination);
      osc.start(t0);
      osc.stop(t0 + dur + 0.02);
    });

    window.setTimeout(() => {
      void ctx.close().catch(() => undefined);
    }, 900);
  } catch {
    // ignore Web Audio failure
  }
}

export function notifyTaskCompletion(options: {
  title: string;
  body: string;
  kind?: 'success' | 'error' | 'info';
  tag?: string;
  force?: boolean;
}): void {
  const kind = options.kind || 'success';
  if (options.force || getNotifySoundEnabled()) {
    playNotificationChime(kind);
  }

  const shouldShowDesktop =
    (options.force || getDesktopNotifyEnabled()) &&
    getDesktopNotifyPermission() === 'granted';
  if (!shouldShowDesktop || typeof Notification === 'undefined') {
    return;
  }

  try {
    const notif = new Notification(options.title, {
      body: options.body,
      tag: options.tag,
      icon: '/favicon.ico',
      silent: true,
    });
    notif.onclick = () => {
      try {
        window.focus();
      } catch {
        // ignore focus restriction
      }
      notif.close();
    };
  } catch {
    // ignore desktop notification error
  }
}
