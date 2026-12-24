import { useCallback, useEffect, useRef, useState } from 'react';
import { addMusic, addToTorrServer, grabRelease, openExternalURL, searchMedia } from '../api/client';
import { SearchIcon } from '../components/Icons';
import { PosterCard } from '../components/PosterCard';
import { ReleaseRow } from '../components/ReleaseRow';
import { formatBytes } from '../lib/format';
import type { MediaItem, MusicArtist, ReleaseCandidate, SlskdItem } from '../types/media';

type Scope = 'all' | 'movie' | 'tv' | 'music' | 'free';

interface SearchTabProps {
  initialQuery?: string;
  initialScope?: Scope;
  onSelectTitle: (item: MediaItem) => void;
  onToast: (msg: string) => void;
  onConsumedSeed: () => void;
}

export function SearchTab({ initialQuery = '', initialScope = 'all', onSelectTitle, onToast, onConsumedSeed }: SearchTabProps) {
  const [query, setQuery] = useState(initialQuery);
  const [scope, setScope] = useState<Scope>(initialScope);
  const [loading, setLoading] = useState(false);
  const [titles, setTitles] = useState<MediaItem[]>([]);
  const [artists, setArtists] = useState<MusicArtist[]>([]);
  const [slskd, setSlskd] = useState<SlskdItem[]>([]);
  const [releases, setReleases] = useState<ReleaseCandidate[]>([]);
  const [searched, setSearched] = useState(false);
  const [busyKey, setBusyKey] = useState<string | null>(null);
  const inputRef = useRef<HTMLInputElement | null>(null);

  const runSearch = useCallback(async (q: string, sc: Scope) => {
    const trimmed = q.trim();
    if (trimmed.length < 2) return;
    setLoading(true);
    setSearched(true);
    try {
      const res = await searchMedia(trimmed, sc);
      setTitles(res.titles || []);
      setArtists(res.artists || []);
      setSlskd(res.slskd || []);
      setReleases(res.releases || []);
    } catch (e) {
      onToast(e instanceof Error ? e.message : 'Ошибка поиска');
    } finally {
      setLoading(false);
    }
  }, [onToast]);

  useEffect(() => {
    if (initialQuery.trim().length >= 2) {
      setQuery(initialQuery);
      setScope(initialScope);
      runSearch(initialQuery, initialScope);
      onConsumedSeed();
    }
  }, [initialQuery, initialScope, onConsumedSeed, runSearch]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.key === '/' || ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k')) && document.activeElement?.tagName !== 'INPUT') {
        e.preventDefault();
        inputRef.current?.focus();
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, []);

  const handleMusicAdd = async (kind: 'artist' | 'slskd', token: string) => {
    setBusyKey(`${kind}:${token}`);
    try {
      const res = await addMusic({ kind, token });
      onToast(res.message);
    } catch (e) {
      onToast(e instanceof Error ? e.message : 'Не удалось добавить');
    } finally {
      setBusyKey(null);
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
      const res = await addToTorrServer({ release_token: release.token, title: release.title });
      if (res.stream_url) {
        onToast('Поток готов в TorrServer');
        openExternalURL(res.stream_url);
      } else {
        onToast('Добавлено в TorrServer');
      }
    } catch (e) {
      onToast(e instanceof Error ? e.message : 'Ошибка TorrServer');
    } finally {
      setBusyKey(null);
    }
  };

  const isEmpty = !loading && searched && titles.length === 0 && artists.length === 0 && slskd.length === 0 && releases.length === 0;

  return (
    <div className="space-y-4">
      <form
        className="flex gap-2"
        onSubmit={(e) => {
          e.preventDefault();
          runSearch(query, scope);
        }}
      >
        <div className="relative flex-1">
          <SearchIcon className="w-4 h-4 absolute left-3.5 top-1/2 -translate-y-1/2 pointer-events-none" />
          <input
            ref={inputRef}
            type="search"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Фильм, сериал, артист или релиз…"
            className="w-full rounded-2xl pl-10 pr-3 py-2.5 text-sm border"
            style={{
              backgroundColor: 'var(--mp-surface)',
              borderColor: 'var(--mp-border)',
              color: 'var(--mp-text)',
            }}
          />
        </div>
        <button
          type="submit"
          disabled={loading || query.trim().length < 2}
          className="px-4 py-2.5 rounded-2xl text-sm font-semibold cursor-pointer disabled:opacity-50"
          style={{ backgroundColor: 'var(--mp-sky)', color: '#061824' }}
        >
          {loading ? '…' : 'Найти'}
        </button>
      </form>

      <div className="flex flex-wrap gap-1.5" role="group" aria-label="Область поиска">
        {([
          ['all', 'Всё'],
          ['movie', 'Кино'],
          ['tv', 'Сериалы'],
          ['music', 'Музыка'],
          ['free', 'Раздачи (Prowlarr)'],
        ] as const).map(([key, label]) => (
          <button
            key={key}
            type="button"
            aria-pressed={scope === key}
            onClick={() => {
              setScope(key);
              if (query.trim().length >= 2) runSearch(query, key);
            }}
            className="px-3 py-1.5 rounded-full text-xs font-medium cursor-pointer border"
            style={
              scope === key
                ? { backgroundColor: 'var(--mp-text)', color: 'var(--mp-bg)', borderColor: 'var(--mp-text)' }
                : { backgroundColor: 'var(--mp-surface)', color: 'var(--mp-muted)', borderColor: 'var(--mp-border)' }
            }
          >
            {label}
          </button>
        ))}
      </div>

      {!searched ? (
        <div className="mp-card rounded-2xl p-6 text-center text-sm" style={{ color: 'var(--mp-muted)' }}>
          Введите название фильма, сериала или исполнителя. Для прямого поиска редких релизов выберите «Раздачи (Prowlarr)».
        </div>
      ) : null}

      {isEmpty ? (
        <div className="mp-card rounded-2xl p-6 text-center text-sm" style={{ color: 'var(--mp-muted)' }}>
          Ничего не найдено по запросу «{query}». Попробуйте английское название или вкладку «Раздачи (Prowlarr)».
        </div>
      ) : null}

      {titles.length > 0 ? (
        <section className="space-y-3">
          <h2 className="text-sm font-semibold">Фильмы и сериалы ({titles.length})</h2>
          <div className="mp-poster-grid">
            {titles.map((item) => (
              <PosterCard key={`${item.media_type}-${item.tmdb_id}`} item={item} onSelect={onSelectTitle} />
            ))}
          </div>
        </section>
      ) : null}

      {artists.length > 0 ? (
        <section className="space-y-2.5">
          <h2 className="text-sm font-semibold">Исполнители (Lidarr)</h2>
          <div className="grid sm:grid-cols-2 gap-2.5">
            {artists.map((art) => (
              <div key={art.token} className="mp-card rounded-2xl p-3 flex items-center justify-between gap-3">
                <div className="min-w-0">
                  <div className="text-sm font-medium truncate">{art.name}</div>
                  <div className="flex items-center gap-2 text-[11px]" style={{ color: 'var(--mp-muted)' }}>
                    {art.in_navidrome ? (
                      <span style={{ color: 'var(--mp-ok)' }}>В Navidrome</span>
                    ) : (
                      <span>Нет в Navidrome</span>
                    )}
                    {art.lidarr_id ? <span>· В Lidarr</span> : null}
                  </div>
                </div>
                <button
                  type="button"
                  disabled={busyKey === `artist:${art.token}`}
                  onClick={() => handleMusicAdd('artist', art.token)}
                  className="shrink-0 px-3 py-1.5 rounded-xl text-xs font-semibold cursor-pointer"
                  style={{ backgroundColor: 'var(--mp-sky-soft)', color: 'var(--mp-sky)' }}
                >
                  {busyKey === `artist:${art.token}` ? '…' : 'В Lidarr'}
                </button>
              </div>
            ))}
          </div>
        </section>
      ) : null}

      {slskd.length > 0 ? (
        <section className="space-y-2.5">
          <h2 className="text-sm font-semibold">Альбомы и треки (slskd)</h2>
          <div className="space-y-2">
            {slskd.map((hit) => (
              <div key={hit.token} className="mp-card rounded-2xl p-3 flex items-center justify-between gap-3">
                <div className="min-w-0 space-y-0.5">
                  <div className="text-xs sm:text-sm font-medium truncate">{hit.title}</div>
                  <div className="text-[11px] tabular-nums" style={{ color: 'var(--mp-muted)' }}>
                    {hit.track_count} тр. · {formatBytes(hit.size_bytes)} · {hit.extension || 'audio'}
                    {hit.bitrate ? ` ${hit.bitrate} kbps` : ''}
                    {hit.has_free_slot ? ' · свободен' : ` · оч. ${hit.queue_length}`}
                  </div>
                </div>
                <button
                  type="button"
                  disabled={busyKey === `slskd:${hit.token}`}
                  onClick={() => handleMusicAdd('slskd', hit.token)}
                  className="shrink-0 px-3 py-1.5 rounded-xl text-xs font-semibold cursor-pointer"
                  style={{ backgroundColor: 'var(--mp-amber-soft)', color: 'var(--mp-amber)' }}
                >
                  {busyKey === `slskd:${hit.token}` ? '…' : 'Скачать'}
                </button>
              </div>
            ))}
          </div>
        </section>
      ) : null}

      {releases.length > 0 ? (
        <section className="space-y-2.5">
          <h2 className="text-sm font-semibold">Прямые раздачи ({releases.length})</h2>
          <div className="space-y-2">
            {releases.map((r) => (
              <ReleaseRow key={r.token} release={r} busyKey={busyKey} onGrab={handleGrab} onStream={handleStream} />
            ))}
          </div>
        </section>
      ) : null}
    </div>
  );
}
