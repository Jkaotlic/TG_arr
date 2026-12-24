import { useEffect, useMemo, useRef, useState } from 'react';
import {
  addToTorrServer,
  createSeerrRequest,
  fetchTitleDetails,
  fetchTitleReleases,
  grabRelease,
  openExternalURL,
} from '../api/client';
import { statusLabel } from '../lib/format';
import type { MediaItem, ReleaseCandidate, TitleDetails } from '../types/media';
import { CloseIcon, PlayIcon } from './Icons';
import { ReleaseRow } from './ReleaseRow';

interface TitleDialogProps {
  item: MediaItem | null;
  onClose: () => void;
  onToast: (msg: string) => void;
}

type QualityFilter = 'all' | '4k' | '1080p' | 'hdr';

export function TitleDialog({ item, onClose, onToast }: TitleDialogProps) {
  const dialogRef = useRef<HTMLDialogElement | null>(null);
  const [details, setDetails] = useState<TitleDetails | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [selectedSeasons, setSelectedSeasons] = useState<number[]>([]);
  const [profileId, setProfileId] = useState<number | undefined>(undefined);
  const [requesting, setRequesting] = useState(false);

  const [releases, setReleases] = useState<ReleaseCandidate[]>([]);
  const [relSource, setRelSource] = useState('');
  const [relLoading, setRelLoading] = useState(false);
  const [relLoaded, setRelLoaded] = useState(false);
  const [relSeason, setRelSeason] = useState<number | undefined>(undefined);
  const [relFilter, setRelFilter] = useState<QualityFilter>('all');
  const [busyKey, setBusyKey] = useState<string | null>(null);
  const [readyStream, setReadyStream] = useState<{ title: string; url: string; embySynced: boolean } | null>(null);

  useEffect(() => {
    const dlg = dialogRef.current;
    if (!dlg) return;
    if (item) {
      if (!dlg.open && typeof dlg.showModal === 'function') {
        dlg.showModal();
      }
      setDetails(null);
      setError('');
      setReleases([]);
      setRelLoaded(false);
      setRelSource('');
      setReadyStream(null);
      setRelFilter('all');
      setLoading(true);
      fetchTitleDetails(item.media_type, item.tmdb_id)
        .then((d) => {
          setDetails(d);
          setProfileId(d.default_profile_id ?? d.profiles[0]?.id);
          if (d.seasons.length > 0) {
            setSelectedSeasons([d.seasons[0].season_number]);
            setRelSeason(d.seasons[0].season_number);
          } else {
            setSelectedSeasons([]);
            setRelSeason(undefined);
          }
        })
        .catch((e: Error) => setError(e.message))
        .finally(() => setLoading(false));
    } else if (dlg.open) {
      dlg.close();
    }
  }, [item]);

  // Light-dismiss fallback for browsers without closedby (Safari / Telegram WebView)
  useEffect(() => {
    const dlg = dialogRef.current;
    if (!dlg) return;
    if ('closedBy' in HTMLDialogElement.prototype) return;
    let pressedOutside = false;
    const isOutside = (e: PointerEvent) => {
      const r = dlg.getBoundingClientRect();
      return e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom;
    };
    const onDown = (e: PointerEvent) => {
      pressedOutside = isOutside(e);
    };
    const onUp = (e: PointerEvent) => {
      if (pressedOutside && isOutside(e)) dlg.close();
    };
    dlg.addEventListener('pointerdown', onDown);
    dlg.addEventListener('pointerup', onUp);
    return () => {
      dlg.removeEventListener('pointerdown', onDown);
      dlg.removeEventListener('pointerup', onUp);
    };
  }, []);

  const filteredReleases = useMemo(() => {
    return releases.filter((r) => {
      if (relFilter === '4k') return r.resolution.includes('2160') || /4k|uhd/i.test(r.title);
      if (relFilter === '1080p') return r.resolution.includes('1080');
      if (relFilter === 'hdr') return Boolean(r.hdr) || /\b(dv|dovi|dolby\.?vision|hdr10\+?)\b/i.test(r.title);
      return true;
    });
  }, [releases, relFilter]);

  const loadReleases = async (season?: number) => {
    if (!item) return;
    setRelLoading(true);
    setRelLoaded(true);
    setReadyStream(null);
    try {
      const res = await fetchTitleReleases(item.media_type, item.tmdb_id, season);
      setReleases(res.releases);
      setRelSource(res.source);
    } catch (e) {
      onToast(e instanceof Error ? e.message : 'Не удалось загрузить раздачи');
    } finally {
      setRelLoading(false);
    }
  };

  const handleRequest = async () => {
    if (!item) return;
    setRequesting(true);
    try {
      await createSeerrRequest({
        media_type: item.media_type,
        tmdb_id: item.tmdb_id,
        title: details?.title || item.title,
        seasons: item.media_type === 'tv' && selectedSeasons.length > 0 ? selectedSeasons : undefined,
        profile_id: profileId,
      });
      onToast(`Запрос отправлен: ${details?.title || item.title}`);
    } catch (e) {
      onToast(e instanceof Error ? e.message : 'Ошибка запроса в Seerr');
    } finally {
      setRequesting(false);
    }
  };

  const handleGrab = async (release: ReleaseCandidate) => {
    setBusyKey(`grab:${release.token}`);
    try {
      const res = await grabRelease(release.token);
      onToast(res.message);
    } catch (e) {
      onToast(e instanceof Error ? e.message : 'Не удалось скачать');
    } finally {
      setBusyKey(null);
    }
  };

  const handleStream = async (release: ReleaseCandidate) => {
    setBusyKey(`ts:${release.token}`);
    try {
      const res = await addToTorrServer({
        release_token: release.token,
        title: details?.title || item?.title || release.title,
        poster: details?.poster_url || item?.poster_url || '',
      });
      if (res.stream_url) {
        setReadyStream({ title: res.title, url: res.stream_url, embySynced: res.emby_synced });
        onToast('Готово к просмотру в TorrServer');
      } else {
        onToast('Торрент добавлен в TorrServer, ждём метаданные');
      }
    } catch (e) {
      onToast(e instanceof Error ? e.message : 'Ошибка TorrServer');
    } finally {
      setBusyKey(null);
    }
  };

  const toggleSeason = (num: number) => {
    setSelectedSeasons((prev) =>
      prev.includes(num) ? prev.filter((x) => x !== num) : [...prev, num].sort((a, b) => a - b),
    );
  };

  const title = details?.title || item?.title || '';
  const backdrop = details?.backdrop_url || item?.backdrop_url || details?.poster_url || item?.poster_url;
  const badge = statusLabel(details?.status || item?.status || 'none');

  return (
    <dialog
      ref={dialogRef}
      {...({ closedby: 'any' } as Record<string, string>)}
      aria-labelledby="title-dialog-heading"
      onClose={() => {
        if (dialogRef.current) dialogRef.current.returnValue = '';
        onClose();
      }}
      className="w-full max-w-2xl rounded-t-3xl md:rounded-3xl m-0 mt-auto md:m-auto max-h-[92dvh] overflow-y-auto shadow-2xl"
    >
      {item ? (
        <div className="relative">
          <div className="relative h-44 sm:h-52 w-full overflow-hidden" style={{ backgroundColor: 'var(--mp-surface-2)' }}>
            {backdrop ? (
              <img src={backdrop} alt="" fetchPriority="low" className="w-full h-full object-cover" />
            ) : null}
            <div
              className="absolute inset-0"
              style={{ background: 'linear-gradient(to top, var(--mp-surface) 4%, rgba(15,18,23,0.45) 55%, rgba(15,18,23,0.35))' }}
            />
            <button
              type="button"
              aria-label="Закрыть"
              onClick={() => dialogRef.current?.close()}
              className="absolute top-3 right-3 w-9 h-9 rounded-full flex items-center justify-center cursor-pointer border"
              style={{ backgroundColor: 'rgba(15,18,23,0.72)', borderColor: 'rgba(255,255,255,0.16)', color: '#fff' }}
            >
              <CloseIcon className="w-4 h-4" />
            </button>
          </div>

          <div className="px-4 sm:px-5 pb-6 -mt-14 relative space-y-4">
            <div className="flex gap-3.5 items-end">
              {(details?.poster_url || item.poster_url) ? (
                <img
                  src={details?.poster_url || item.poster_url || ''}
                  alt={title}
                  className="w-24 sm:w-28 aspect-[2/3] object-cover rounded-2xl border shrink-0 shadow-lg"
                  style={{ borderColor: 'var(--mp-border)' }}
                />
              ) : null}
              <div className="min-w-0 pb-1 space-y-1">
                <h1 id="title-dialog-heading" className="text-lg sm:text-xl font-semibold leading-tight">
                  {title}
                </h1>
                <div className="flex flex-wrap items-center gap-2 text-xs tabular-nums" style={{ color: 'var(--mp-muted)' }}>
                  {(details?.rating || item.rating) ? (
                    <span className="font-semibold" style={{ color: 'var(--mp-amber)' }}>
                      ★ {(details?.rating || item.rating || 0).toFixed(1)}
                    </span>
                  ) : null}
                  <span>{details?.year || item.year || '—'}</span>
                  {details?.runtime ? <span>{details.runtime} мин</span> : null}
                  {badge ? (
                    <span
                      className="px-2 py-0.5 rounded-full text-[11px] font-semibold"
                      style={{
                        backgroundColor: badge.tone === 'ok' ? 'var(--mp-ok-soft)' : 'var(--mp-amber-soft)',
                        color: badge.tone === 'ok' ? 'var(--mp-ok)' : 'var(--mp-amber)',
                      }}
                    >
                      {badge.text}
                    </span>
                  ) : null}
                </div>
                {details?.genres?.length ? (
                  <div className="text-[11.5px] truncate" style={{ color: 'var(--mp-muted)' }}>
                    {details.genres.join(', ')}
                  </div>
                ) : null}
              </div>
            </div>

            {error ? (
              <div className="p-3 rounded-xl text-xs" style={{ backgroundColor: 'var(--mp-err-soft)', color: 'var(--mp-err)' }}>
                {error}
              </div>
            ) : null}

            {(details?.overview || item.overview) ? (
              <p className="text-[13px] leading-relaxed" style={{ color: 'var(--mp-muted)' }}>
                {details?.overview || item.overview}
              </p>
            ) : null}

            {details?.emby_url ? (
              <button
                type="button"
                onClick={() => openExternalURL(details.emby_url!)}
                className="w-full py-2.5 rounded-2xl text-sm font-semibold inline-flex items-center justify-center gap-2 cursor-pointer"
                style={{ backgroundColor: 'var(--mp-ok)', color: '#052318' }}
              >
                <PlayIcon className="w-4 h-4" />
                Смотреть в Emby
              </button>
            ) : null}

            {/* Auto request via Seerr */}
            <section className="mp-subcard rounded-2xl p-3.5 space-y-3">
              <div className="flex items-center justify-between gap-2">
                <h2 className="text-sm font-semibold">Авто-скачивание через Seerr</h2>
                {loading ? <span className="text-xs" style={{ color: 'var(--mp-muted)' }}>Загрузка…</span> : null}
              </div>

              {item.media_type === 'tv' && details?.seasons.length ? (
                <div className="space-y-1.5">
                  <div className="text-xs" style={{ color: 'var(--mp-muted)' }}>Сезоны</div>
                  <div className="flex flex-wrap gap-1.5">
                    {details.seasons.map((s) => {
                      const active = selectedSeasons.includes(s.season_number);
                      return (
                        <button
                          key={s.season_number}
                          type="button"
                          onClick={() => toggleSeason(s.season_number)}
                          className="px-2.5 py-1 rounded-xl text-xs font-medium cursor-pointer border tabular-nums"
                          style={
                            active
                              ? { backgroundColor: 'var(--mp-sky-soft)', borderColor: 'var(--mp-sky)', color: 'var(--mp-sky)' }
                              : { backgroundColor: 'var(--mp-surface)', borderColor: 'var(--mp-border)', color: 'var(--mp-muted)' }
                          }
                        >
                          S{String(s.season_number).padStart(2, '0')} · {s.episode_count} эп.
                        </button>
                      );
                    })}
                  </div>
                </div>
              ) : null}

              <div className="flex flex-wrap items-center gap-2">
                {details?.profiles.length ? (
                  <select
                    aria-label="Профиль качества"
                    value={profileId ?? ''}
                    onChange={(e) => setProfileId(Number(e.target.value) || undefined)}
                    className="flex-1 min-w-[160px] rounded-xl px-3 py-2 text-xs border"
                    style={{
                      backgroundColor: 'var(--mp-surface)',
                      borderColor: 'var(--mp-border)',
                      color: 'var(--mp-text)',
                    }}
                  >
                    {details.profiles.map((p) => (
                      <option key={p.id} value={p.id}>
                        {p.name}
                      </option>
                    ))}
                  </select>
                ) : null}
                <button
                  type="button"
                  disabled={requesting || loading}
                  onClick={handleRequest}
                  className="px-4 py-2 rounded-xl text-xs font-semibold cursor-pointer disabled:opacity-60"
                  style={{ backgroundColor: 'var(--mp-amber)', color: '#241702' }}
                >
                  {requesting ? 'Отправляю…' : 'Скачать авто'}
                </button>
              </div>
            </section>

            {/* Manual release picker */}
            <section className="space-y-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h2 className="text-sm font-semibold">Выбрать раздачу (озвучка, сиды, TorrServer)</h2>
                <button
                  type="button"
                  disabled={relLoading}
                  onClick={() => loadReleases(item.media_type === 'tv' ? relSeason : undefined)}
                  className="px-3 py-1.5 rounded-xl text-xs font-semibold cursor-pointer border disabled:opacity-60"
                  style={{
                    backgroundColor: 'var(--mp-sky-soft)',
                    borderColor: 'rgba(56,189,248,0.35)',
                    color: 'var(--mp-sky)',
                  }}
                >
                  {relLoading ? 'Ищу…' : relLoaded ? 'Обновить список' : 'Показать раздачи'}
                </button>
              </div>

              {item.media_type === 'tv' && details?.seasons.length ? (
                <div className="flex items-center gap-2 text-xs">
                  <span style={{ color: 'var(--mp-muted)' }}>Сезон для поиска:</span>
                  <select
                    aria-label="Сезон для поиска раздач"
                    value={relSeason ?? ''}
                    onChange={(e) => {
                      const val = Number(e.target.value) || undefined;
                      setRelSeason(val);
                      if (relLoaded) loadReleases(val);
                    }}
                    className="rounded-lg px-2 py-1 border text-xs"
                    style={{ backgroundColor: 'var(--mp-surface-2)', borderColor: 'var(--mp-border)', color: 'var(--mp-text)' }}
                  >
                    <option value="">Любой</option>
                    {details.seasons.map((s) => (
                      <option key={s.season_number} value={s.season_number}>
                        Сезон {s.season_number}
                      </option>
                    ))}
                  </select>
                </div>
              ) : null}

              {readyStream ? (
                <div
                  className="rounded-2xl p-3 border flex flex-wrap items-center justify-between gap-2"
                  style={{ backgroundColor: 'var(--mp-ok-soft)', borderColor: 'rgba(52,211,153,0.4)' }}
                >
                  <div className="text-xs min-w-0">
                    <div className="font-semibold" style={{ color: 'var(--mp-ok)' }}>
                      Поток готов в TorrServer{readyStream.embySynced ? ' · Emby обновлён' : ''}
                    </div>
                    <div className="truncate" style={{ color: 'var(--mp-text)' }}>{readyStream.title}</div>
                  </div>
                  <button
                    type="button"
                    onClick={() => openExternalURL(readyStream.url)}
                    className="px-3 py-1.5 rounded-xl text-xs font-semibold cursor-pointer"
                    style={{ backgroundColor: 'var(--mp-ok)', color: '#052318' }}
                  >
                    Открыть поток
                  </button>
                </div>
              ) : null}

              {relLoaded && !relLoading ? (
                <>
                  <div className="flex flex-wrap items-center gap-1.5">
                    {([
                      ['all', `Все (${releases.length})`],
                      ['4k', '4K'],
                      ['1080p', '1080p'],
                      ['hdr', 'HDR / DV'],
                    ] as const).map(([key, label]) => (
                      <button
                        key={key}
                        type="button"
                        onClick={() => setRelFilter(key)}
                        className="px-2.5 py-1 rounded-full text-[11px] font-medium cursor-pointer border"
                        style={
                          relFilter === key
                            ? { backgroundColor: 'var(--mp-text)', color: 'var(--mp-bg)', borderColor: 'var(--mp-text)' }
                            : { backgroundColor: 'var(--mp-surface-2)', color: 'var(--mp-muted)', borderColor: 'var(--mp-border)' }
                        }
                      >
                        {label}
                      </button>
                    ))}
                    {relSource ? (
                      <span className="ml-auto text-[11px]" style={{ color: 'var(--mp-muted)' }}>
                        Источник: {relSource === 'arr' ? '*arr' : 'Prowlarr'}
                      </span>
                    ) : null}
                  </div>
                  {filteredReleases.length === 0 ? (
                    <div className="text-xs py-4 text-center" style={{ color: 'var(--mp-muted)' }}>
                      Раздачи по выбранному фильтру не найдены.
                    </div>
                  ) : (
                    <div className="space-y-2">
                      {filteredReleases.map((r) => (
                        <ReleaseRow
                          key={r.token}
                          release={r}
                          busyKey={busyKey}
                          onGrab={handleGrab}
                          onStream={handleStream}
                        />
                      ))}
                    </div>
                  )}
                </>
              ) : null}
            </section>
          </div>
        </div>
      ) : null}
    </dialog>
  );
}
