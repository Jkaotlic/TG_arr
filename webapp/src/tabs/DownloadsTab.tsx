import { useCallback, useEffect, useState } from 'react';
import { fetchDownloads, openExternalURL, runDownloadAction } from '../api/client';
import { formatBytes, formatETA, formatSpeed, qbitStateLabel } from '../lib/format';
import type { DownloadsResponse } from '../types/media';

interface DownloadsTabProps {
  onToast: (msg: string) => void;
  onActiveCount: (count: number) => void;
}

export function DownloadsTab({ onToast, onActiveCount }: DownloadsTabProps) {
  const [data, setData] = useState<DownloadsResponse | null>(null);
  const [error, setError] = useState('');
  const [confirmDelete, setConfirmDelete] = useState<string | null>(null);
  const [busyHash, setBusyHash] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const res = await fetchDownloads();
      setData(res);
      setError('');
      const active =
        res.qbittorrent.torrents.filter((t) => t.progress < 1).length +
        res.slskd.transfers.length;
      onActiveCount(active);
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Ошибка загрузки');
    }
  }, [onActiveCount]);

  useEffect(() => {
    load();
    const timer = window.setInterval(load, 3000);
    return () => window.clearInterval(timer);
  }, [load]);

  const act = async (action: string, hash?: string, msg?: string) => {
    setBusyHash(hash || action);
    try {
      await runDownloadAction(action, hash);
      if (msg) onToast(msg);
      setConfirmDelete(null);
      await load();
    } catch (e) {
      onToast(e instanceof Error ? e.message : 'Ошибка действия');
    } finally {
      setBusyHash(null);
    }
  };

  if (!data && !error) {
    return <div className="mp-card rounded-2xl p-6 text-sm text-center" style={{ color: 'var(--mp-muted)' }}>Загружаю очереди…</div>;
  }

  const qb = data?.qbittorrent;
  const ts = data?.torrserver;
  const sk = data?.slskd;

  return (
    <div className="space-y-5">
      {error ? (
        <div className="mp-card rounded-2xl p-3 text-xs" style={{ color: 'var(--mp-err)' }}>
          {error}
        </div>
      ) : null}

      {/* qBittorrent */}
      <section className="space-y-3">
        <div className="mp-card rounded-2xl p-3.5 flex flex-wrap items-center justify-between gap-3">
          <div className="space-y-0.5">
            <h2 className="text-sm font-semibold">qBittorrent</h2>
            <div className="flex items-center gap-3 text-xs tabular-nums" style={{ color: 'var(--mp-muted)' }}>
              <span style={{ color: 'var(--mp-sky)' }}>↓ {formatSpeed(qb?.dl_speed || 0)}</span>
              <span style={{ color: 'var(--mp-ok)' }}>↑ {formatSpeed(qb?.up_speed || 0)}</span>
            </div>
          </div>
          {qb?.enabled ? (
            <button
              type="button"
              disabled={busyHash === 'toggle_alt_speed'}
              onClick={() => act('toggle_alt_speed', undefined, qb.alt_speed ? 'Лимит снят' : 'Лимит скорости включён')}
              className="px-3 py-1.5 rounded-xl text-xs font-semibold cursor-pointer border"
              style={
                qb.alt_speed
                  ? { backgroundColor: 'var(--mp-amber-soft)', borderColor: 'var(--mp-amber)', color: 'var(--mp-amber)' }
                  : { backgroundColor: 'var(--mp-surface-2)', borderColor: 'var(--mp-border)', color: 'var(--mp-muted)' }
              }
            >
              {qb.alt_speed ? 'Лимит вкл' : 'Лимит выкл'}
            </button>
          ) : null}
        </div>

        {qb?.error ? (
          <div className="text-xs px-2" style={{ color: 'var(--mp-err)' }}>{qb.error}</div>
        ) : qb?.torrents.length === 0 ? (
          <div className="mp-subcard rounded-2xl p-4 text-xs text-center" style={{ color: 'var(--mp-muted)' }}>
            Активных торрентов в qBittorrent нет.
          </div>
        ) : (
          <div className="space-y-2.5">
            {qb?.torrents.map((t) => {
              const pct = Math.round(t.progress * 1000) / 10;
              const isPaused = t.state.toLowerCase().includes('paused') || t.state.toLowerCase().includes('stopped');
              return (
                <div key={t.hash} className="mp-card rounded-2xl p-3.5 space-y-2">
                  <div className="flex items-start justify-between gap-2">
                    <div className="text-[13px] font-medium leading-snug break-words min-w-0">
                      {t.name}
                    </div>
                    <span className="shrink-0 text-[11px] font-semibold tabular-nums" style={{ color: pct >= 100 ? 'var(--mp-ok)' : 'var(--mp-sky)' }}>
                      {pct.toFixed(1)}%
                    </span>
                  </div>

                  <div className="w-full h-1.5 rounded-full overflow-hidden" style={{ backgroundColor: 'var(--mp-surface-2)' }}>
                    <div
                      className="h-full rounded-full transition-all duration-500"
                      style={{
                        width: `${Math.min(100, Math.max(0, pct))}%`,
                        backgroundColor: pct >= 100 ? 'var(--mp-ok)' : isPaused ? 'var(--mp-amber)' : 'var(--mp-sky)',
                      }}
                    />
                  </div>

                  <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-[11px] tabular-nums" style={{ color: 'var(--mp-muted)' }}>
                    <span>{qbitStateLabel(t.state)}</span>
                    <span>{formatBytes(t.size)}</span>
                    {t.download_speed > 0 ? <span>↓ {formatSpeed(t.download_speed)}</span> : null}
                    {t.progress < 1 ? <span>ETA {formatETA(t.eta)}</span> : null}
                    <span>сиды {t.seeds}</span>
                    {t.category ? <span>· {t.category}</span> : null}
                  </div>

                  <div className="flex items-center gap-2 pt-0.5">
                    <button
                      type="button"
                      disabled={busyHash === t.hash}
                      onClick={() => act(isPaused ? 'resume' : 'pause', t.hash, isPaused ? 'Возобновлено' : 'На паузе')}
                      className="px-2.5 py-1 rounded-xl text-xs font-medium cursor-pointer border"
                      style={{ backgroundColor: 'var(--mp-surface-2)', borderColor: 'var(--mp-border)', color: 'var(--mp-text)' }}
                    >
                      {isPaused ? 'Продолжить' : 'Пауза'}
                    </button>
                    {confirmDelete === t.hash ? (
                      <>
                        <button
                          type="button"
                          onClick={() => act('delete', t.hash, 'Удалён из очереди')}
                          className="px-2.5 py-1 rounded-xl text-xs font-semibold cursor-pointer"
                          style={{ backgroundColor: 'var(--mp-err-soft)', color: 'var(--mp-err)' }}
                        >
                          Убрать торрент
                        </button>
                        <button
                          type="button"
                          onClick={() => setConfirmDelete(null)}
                          className="px-2 py-1 text-xs cursor-pointer bg-transparent border-0"
                          style={{ color: 'var(--mp-muted)' }}
                        >
                          Отмена
                        </button>
                      </>
                    ) : (
                      <button
                        type="button"
                        onClick={() => setConfirmDelete(t.hash)}
                        className="px-2.5 py-1 rounded-xl text-xs cursor-pointer bg-transparent border-0"
                        style={{ color: 'var(--mp-muted)' }}
                      >
                        Удалить
                      </button>
                    )}
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </section>

      {/* TorrServer */}
      {ts?.enabled ? (
        <section className="space-y-2.5">
          <div className="flex items-center justify-between">
            <h2 className="text-sm font-semibold">TorrServer</h2>
            <span className="text-xs tabular-nums" style={{ color: 'var(--mp-muted)' }}>
              Кэш {formatBytes(ts.cache_size)}
            </span>
          </div>
          {ts.torrents.length === 0 ? (
            <div className="mp-subcard rounded-2xl p-4 text-xs text-center" style={{ color: 'var(--mp-muted)' }}>
              В TorrServer сейчас нет раздач.
            </div>
          ) : (
            <div className="space-y-2">
              {ts.torrents.map((item) => (
                <div key={item.hash} className="mp-card rounded-2xl p-3 flex flex-wrap items-center justify-between gap-2">
                  <div className="min-w-0">
                    <div className="text-xs sm:text-sm font-medium truncate">{item.title}</div>
                    <div className="text-[11px] tabular-nums" style={{ color: 'var(--mp-muted)' }}>
                      {formatBytes(item.size)} {item.stat_string ? `· ${item.stat_string}` : ''}
                    </div>
                  </div>
                  <div className="flex items-center gap-2">
                    {item.stream_url ? (
                      <button
                        type="button"
                        onClick={() => openExternalURL(item.stream_url!)}
                        className="px-2.5 py-1 rounded-xl text-xs font-semibold cursor-pointer"
                        style={{ backgroundColor: 'var(--mp-ok-soft)', color: 'var(--mp-ok)' }}
                      >
                        Смотреть
                      </button>
                    ) : null}
                    <button
                      type="button"
                      onClick={() => act('torrserver_delete', item.hash, 'Удалено из TorrServer')}
                      className="px-2.5 py-1 rounded-xl text-xs cursor-pointer"
                      style={{ backgroundColor: 'var(--mp-err-soft)', color: 'var(--mp-err)' }}
                    >
                      Убрать
                    </button>
                  </div>
                </div>
              ))}
            </div>
          )}
        </section>
      ) : null}

      {/* slskd */}
      {sk?.enabled && sk.transfers.length > 0 ? (
        <section className="space-y-2.5">
          <h2 className="text-sm font-semibold">Музыка (slskd)</h2>
          <div className="space-y-2">
            {sk.transfers.map((tr) => {
              const pct = tr.size > 0 ? Math.round((tr.transferred / tr.size) * 100) : 0;
              return (
                <div key={tr.id || tr.filename} className="mp-card rounded-2xl p-3 space-y-1.5">
                  <div className="flex items-center justify-between gap-2 text-xs">
                    <span className="truncate font-medium">{tr.filename}</span>
                    <span className="tabular-nums shrink-0" style={{ color: 'var(--mp-amber)' }}>{pct}%</span>
                  </div>
                  <div className="text-[11px] tabular-nums" style={{ color: 'var(--mp-muted)' }}>
                    {tr.state} · {formatBytes(tr.transferred)} / {formatBytes(tr.size)}
                  </div>
                </div>
              );
            })}
          </div>
        </section>
      ) : null}
    </div>
  );
}
