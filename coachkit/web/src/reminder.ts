/**
 * The daily reminder from the browser's side: the service worker that shows it, the push
 * subscription it is sent to, and the coach's routes that keep it (`/api/coach/reminder`).
 *
 * Opt-in only. Turning it on asks the browser's permission at that moment, never before.
 *
 * @module coachkit/reminder
 */
import { t } from '@montymi/designkit';

import { localTimeZone } from './api';
import { coachHost, words } from './host';

export interface ReminderSettings {
  at: string;
  quiet_from: string | null;
  quiet_to: string | null;
  tz: string;
}

export interface ReminderView {
  /** Whether this server can send reminders at all. */
  available: boolean;
  public_key: string | null;
  reminder: ReminderSettings | null;
}

/** Why a reminder cannot be turned on in this browser, in words, or null when it can. */
export function unsupportedReason(): string | null {
  if (typeof window === 'undefined') return t('Reminders need a browser.');
  if (!('serviceWorker' in navigator) || !('PushManager' in window)) {
    const ios = /iPhone|iPad|iPod/.test(navigator.userAgent);
    return ios
      ? t(
          'On an iPhone, add {app} to your Home Screen first (Share, then Add to Home Screen), and turn the reminder on from there.',
          { app: words().app },
        )
      : t('This browser cannot show reminders.');
  }
  return null;
}

/** Register the service worker. Harmless where it is not supported. */
export function registerServiceWorker(): void {
  if (typeof navigator === 'undefined' || !('serviceWorker' in navigator)) return;
  void navigator.serviceWorker.register('/sw.js').catch(() => undefined);
}

export function fetchReminder(signal?: AbortSignal): Promise<ReminderView> {
  return coachHost().get('/api/coach/reminder', signal);
}

function keyBytes(base64url: string): Uint8Array<ArrayBuffer> {
  const padded =
    base64url.replace(/-/g, '+').replace(/_/g, '/') + '='.repeat((4 - (base64url.length % 4)) % 4);
  const raw = atob(padded);
  const bytes = new Uint8Array(new ArrayBuffer(raw.length));
  for (let i = 0; i < raw.length; i += 1) bytes[i] = raw.charCodeAt(i);
  return bytes;
}

/**
 * Turn the reminder on (or change it): ask permission, subscribe this browser, keep it.
 * Throws with a sentence to show when the browser or the person says no.
 */
export async function saveReminder(
  publicKey: string,
  settings: Omit<ReminderSettings, 'tz'>,
): Promise<ReminderView> {
  const permission = await Notification.requestPermission();
  if (permission !== 'granted') {
    throw new Error(
      t('Notifications are off for {app}. Allow them in the browser to get a reminder.', {
        app: words().app,
      }),
    );
  }
  const registration = await navigator.serviceWorker.ready;
  const subscription =
    (await registration.pushManager.getSubscription()) ??
    (await registration.pushManager.subscribe({
      userVisibleOnly: true,
      applicationServerKey: keyBytes(publicKey),
    }));
  return coachHost().send('PUT', '/api/coach/reminder', {
    subscription: subscription.toJSON(),
    ...settings,
    tz: localTimeZone() || 'UTC',
  });
}

/** Turn the reminder off, here and in this browser. */
export async function removeReminder(): Promise<ReminderView> {
  const registration = await navigator.serviceWorker?.getRegistration();
  const subscription = await registration?.pushManager.getSubscription();
  await subscription?.unsubscribe().catch(() => undefined);
  return coachHost().send('DELETE', '/api/coach/reminder');
}
