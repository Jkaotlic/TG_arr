import { useCallback, useEffect, useState } from 'react';
import { fetchNotifications, openExternalURL } from '../api/client';
import { formatTimeAgo } from '../lib/format';
import type { NotificationItem } from '../types/media';

const KIND_FILTERS = [
  ['all', 'Все'],
  ['library', 'Библиотека'],
  ['download', 'Загрузки'],
  ['music', 'Музыка'],
  ['seerr', 'Seerr'],
  ['alert', 'Алерты'],
] as const;

const KIND_META: Record<string, { label: string; color: string; bg: string }> = {
  library: { label: 'Библиотека', color: 'var(--mp-ok)', bg: 'var(--mp-ok-soft)' },
  download: { label: 'Загрузка', color: 'var(--mp-sky)', bg: 'var(--mp-sky-soft)' },
  music: { label: 'Музыка', color: 'var(--mp-amber)', bg: 'var(--mp-amber-soft)' },
  seerr: { label: 'Seerr', color: 'var(--mp-sky)', bg: 'var(--mp-sky-soft)' },
  alert: { label: 'Алерт', color: 'var(--mp-err)', bg: 'var(--mp-err-soft)' },
};

interface NotificationsTabProps {
  refreshKey: number;
}

export function NotificationsTab({ refreshKey }: NotificationsTabProps) {
  const [kind, setKind] = useState<string>('all');
  const [items, setItems] = useState<NotificationItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  const load = useCallback(async (k: string) => {
    setLoading(true);
    setError('');
    try {
      const res = await fetchNotifications(k, 60);
      setItems(res.items || []);
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Ошибка загрузки уведомлений');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    load(kind);
  }, [kind, refreshKey, load]);

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap gap-1.5" role="group" aria-label="Фильтр уведомлений">
        {KIND_FILTERS.map(([key, label]) => (
          <button
            key={key}
            type="button"
            aria-pressed={kind === key}
            onClick={() => setKind(key)}
            className="px-3 py-1.5 rounded-full text-xs font-medium cursor-pointer border"
            style={
              kind === key
                ? { backgroundColor: 'var(--mp-text)', color: 'var(--mp-bg)', borderColor: 'var(--mp-text)' }
                : { backgroundColor: 'var(--mp-surface)', color: 'var(--mp-muted)', borderColor: 'var(--mp-border)' }
            }
          >
            {label}
          </button>
        ))}
      </div>

      {error ? (
        <div className="mp-card rounded-2xl p-3 text-xs" style={{ color: 'var(--mp-err)' }}>
          {error}
        </div>
      ) : null}

      {loading ? (
        <div className="mp-card rounded-2xl p-6 text-xs text-center" style={{ color: 'var(--mp-muted)' }}>
          Загружаю историю…
        </div>
      ) : items.length === 0 ? (
        <div className="mp-card rounded-2xl p-6 text-xs text-center" style={{ color: 'var(--mp-muted)' }}>
          Уведомлений пока нет.
        </div>
      ) : (
        <div className="space-y-2">
          {items.map((n) => {
            const meta = KIND_META[n.kind] ?? { label: n.kind, color: 'var(--mp-muted)', bg: 'var(--mp-surface-2)' };
            return (
              <div key={n.id} className="mp-card rounded-2xl p-3.5 space-y-1.5">
                <div className="flex items-center justify-between gap-2 text-[11px]">
                  <span className="px-2 py-0.5 rounded-full font-semibold" style={{ backgroundColor: meta.bg, color: meta.color }}>
                    {meta.label}
                  </span>
                  <span className="tabular-nums" style={{ color: 'var(--mp-muted)' }}>
                    {formatTimeAgo(n.created_at)}
                  </span>
                </div>
                <div className="text-[13px] font-medium leading-snug break-words">{n.title}</div>
                {n.detail ? (
                  <div className="text-xs leading-relaxed break-words" style={{ color: 'var(--mp-muted)' }}>
                    {n.detail}
                  </div>
                ) : null}
                {n.url ? (
                  <button
                    type="button"
                    onClick={() => openExternalURL(n.url!)}
                    className="text-xs font-semibold cursor-pointer bg-transparent border-0 p-0"
                    style={{ color: 'var(--mp-sky)' }}
                  >
                    Открыть
                  </button>
                ) : null}
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
