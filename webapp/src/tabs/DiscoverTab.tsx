import { useCallback, useEffect, useRef, useState } from 'react';
import type { MouseEvent as ReactMouseEvent, PointerEvent as ReactPointerEvent, ReactNode } from 'react';
import { fetchDiscover } from '../api/client';
import { PosterCard } from '../components/PosterCard';
import { PlayIcon } from '../components/Icons';
import type { MediaItem, TrendingArtist } from '../types/media';

type MediaKind = 'trending' | 'movies' | 'tv';
type SectionFilter = 'all' | MediaKind | 'music';

interface PagedMedia {
  items: MediaItem[];
  page: number;
  totalPages: number;
  loadingMore: boolean;
}

const EMPTY_PAGED: PagedMedia = {
  items: [],
  page: 1,
  totalPages: 1,
  loadingMore: false,
};

const SECTION_LABELS: Record<SectionFilter, string> = {
  all: 'Всё',
  trending: 'В тренде',
  movies: 'Фильмы',
  tv: 'Сериалы',
  music: 'Музыка',
};

const SHELF_TITLES: Record<MediaKind, string> = {
  trending: 'Сейчас в тренде',
  movies: 'Топ фильмы',
  tv: 'Топ сериалы',
};

function mergeUniqueMedia(prev: MediaItem[], next: MediaItem[]): MediaItem[] {
  const seen = new Set(prev.map((x) => `${x.media_type}-${x.tmdb_id}`));
  const merged = [...prev];
  for (const item of next) {
    const key = `${item.media_type}-${item.tmdb_id}`;
    if (!seen.has(key)) {
      seen.add(key);
      merged.push(item);
    }
  }
  return merged;
}

interface DiscoverTabProps {
  refreshKey: number;
  onSelectTitle: (item: MediaItem) => void;
  onSearchArtist: (name: string) => void;
}

export function DiscoverTab({ refreshKey, onSelectTitle, onSearchArtist }: DiscoverTabProps) {
  const [section, setSection] = useState<SectionFilter>('all');
  const [media, setMedia] = useState<Record<MediaKind, PagedMedia>>({
    trending: EMPTY_PAGED,
    movies: EMPTY_PAGED,
    tv: EMPTY_PAGED,
  });
  const [music, setMusic] = useState<TrendingArtist[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const mediaRef = useRef(media);
  mediaRef.current = media;

  useEffect(() => {
    let active = true;
    setLoading(true);
    setError('');
    Promise.all([
      fetchDiscover('trending', 1),
      fetchDiscover('movies', 1),
      fetchDiscover('tv', 1),
      fetchDiscover('music', 1).catch(() => ({ items: [] as TrendingArtist[], page: 1, total_pages: 1 })),
    ])
      .then(([tr, mv, ser, mu]) => {
        if (!active) return;
        setMedia({
          trending: {
            items: (tr.items as MediaItem[]) || [],
            page: tr.page ?? 1,
            totalPages: tr.total_pages ?? 1,
            loadingMore: false,
          },
          movies: {
            items: (mv.items as MediaItem[]) || [],
            page: mv.page ?? 1,
            totalPages: mv.total_pages ?? 1,
            loadingMore: false,
          },
          tv: {
            items: (ser.items as MediaItem[]) || [],
            page: ser.page ?? 1,
            totalPages: ser.total_pages ?? 1,
            loadingMore: false,
          },
        });
        setMusic((mu.items as TrendingArtist[]) || []);
      })
      .catch((e: Error) => {
        if (active) setError(e.message);
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [refreshKey]);

  const loadMore = useCallback(async (kind: MediaKind) => {
    const cur = mediaRef.current[kind];
    if (cur.loadingMore || cur.page >= cur.totalPages) return;
    const nextPage = cur.page + 1;
    mediaRef.current = {
      ...mediaRef.current,
      [kind]: { ...cur, loadingMore: true },
    };
    setMedia(mediaRef.current);

    try {
      const res = await fetchDiscover(kind, nextPage);
      const nextItems = (res.items as MediaItem[]) || [];
      setMedia((prev) => {
        const latest = prev[kind];
        const nextState = {
          ...prev,
          [kind]: {
            items: mergeUniqueMedia(latest.items, nextItems),
            page: res.page ?? nextPage,
            totalPages: res.total_pages ?? latest.totalPages,
            loadingMore: false,
          },
        };
        mediaRef.current = nextState;
        return nextState;
      });
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Ошибка загрузки следующей страницы');
      setMedia((prev) => {
        const nextState = {
          ...prev,
          [kind]: { ...prev[kind], loadingMore: false },
        };
        mediaRef.current = nextState;
        return nextState;
      });
    }
  }, []);

  const trendingItems = media.trending.items;
  const hero = trendingItems.find((x) => x.backdrop_url || x.poster_url) ?? trendingItems[0];

  const filterBar = (
    <div className="flex items-center gap-2 overflow-x-auto mp-h-scroll pb-1" role="tablist" aria-label="Раздел подборок">
      {(['all', 'trending', 'movies', 'tv', 'music'] as SectionFilter[]).map((key) => {
        const active = section === key;
        return (
          <button
            key={key}
            type="button"
            role="tab"
            aria-selected={active}
            onClick={() => setSection(key)}
            className="shrink-0 px-3.5 py-1.5 rounded-full text-xs font-medium cursor-pointer border transition-colors"
            style={{
              backgroundColor: active ? 'var(--mp-sky-soft)' : 'var(--mp-surface)',
              borderColor: active ? 'var(--mp-sky)' : 'var(--mp-border)',
              color: active ? 'var(--mp-sky)' : 'var(--mp-muted)',
            }}
          >
            {SECTION_LABELS[key]}
          </button>
        );
      })}
    </div>
  );

  const renderGridSection = (kind: MediaKind) => {
    const data = media[kind];
    return (
      <section className="space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-3">
            <button
              type="button"
              onClick={() => setSection('all')}
              className="px-2.5 py-1 rounded-lg text-xs cursor-pointer border"
              style={{
                backgroundColor: 'var(--mp-surface)',
                borderColor: 'var(--mp-border)',
                color: 'var(--mp-text)',
              }}
            >
              ← Все подборки
            </button>
            <h2 className="text-base sm:text-lg font-semibold">{SHELF_TITLES[kind]}</h2>
          </div>
          <span className="text-xs tabular-nums" style={{ color: 'var(--mp-muted)' }}>
            Показано {data.items.length} · стр. {data.page} из {data.totalPages}
          </span>
        </div>

        <div className="mp-poster-grid">
          {data.items.map((item) => (
            <PosterCard key={`${item.media_type}-${item.tmdb_id}`} item={item} onSelect={onSelectTitle} />
          ))}
        </div>

        {data.page < data.totalPages ? (
          <div className="flex justify-center pt-2">
            <button
              type="button"
              onClick={() => void loadMore(kind)}
              disabled={data.loadingMore}
              className="px-5 py-2.5 rounded-xl text-sm font-medium cursor-pointer border disabled:opacity-60"
              style={{
                backgroundColor: 'var(--mp-surface)',
                borderColor: 'var(--mp-border)',
                color: 'var(--mp-text)',
              }}
            >
              {data.loadingMore ? 'Загрузка…' : 'Показать ещё'}
            </button>
          </div>
        ) : null}
      </section>
    );
  };

  return (
    <div className="space-y-5">
      <p className="sr-only" role="status">
        {loading ? 'Загрузка подборок' : ''}
      </p>

      {filterBar}

      {error ? (
        <div className="mp-card rounded-2xl p-4 text-sm" style={{ color: 'var(--mp-err)', borderColor: 'rgba(248,113,113,0.35)' }}>
          Не удалось загрузить подборки Seerr: {error}
        </div>
      ) : null}

      {loading ? (
        <div className="skeleton space-y-5" aria-busy="true" inert aria-hidden="true">
          <div className="sk-fill w-full h-56 sm:h-72 rounded-3xl" />
          <div className="mp-poster-shelf">
            {[0, 1, 2, 3, 4, 5].map((i) => (
              <div key={i} className="sk-fill w-full aspect-[2/3] rounded-2xl" />
            ))}
          </div>
        </div>
      ) : section === 'trending' || section === 'movies' || section === 'tv' ? (
        renderGridSection(section)
      ) : section === 'music' ? (
        <section className="space-y-4">
          <div className="flex items-center gap-3">
            <button
              type="button"
              onClick={() => setSection('all')}
              className="px-2.5 py-1 rounded-lg text-xs cursor-pointer border"
              style={{
                backgroundColor: 'var(--mp-surface)',
                borderColor: 'var(--mp-border)',
                color: 'var(--mp-text)',
              }}
            >
              ← Все подборки
            </button>
            <h2 className="text-base sm:text-lg font-semibold">Популярные исполнители</h2>
          </div>
          <div className="grid grid-cols-3 sm:grid-cols-5 md:grid-cols-7 gap-4">
            {music.map((art) => (
              <button
                key={art.deezer_id ?? art.name}
                type="button"
                onClick={() => onSearchArtist(art.name)}
                className="text-center space-y-1.5 cursor-pointer bg-transparent border-0 p-0"
              >
                <div
                  className="w-20 h-20 mx-auto rounded-full overflow-hidden border"
                  style={{ borderColor: 'var(--mp-border)', backgroundColor: 'var(--mp-surface-2)' }}
                >
                  {art.picture_url ? (
                    <img src={art.picture_url} alt={art.name} loading="lazy" className="w-full h-full object-cover" />
                  ) : null}
                </div>
                <div className="text-xs font-medium truncate" style={{ color: 'var(--mp-text)' }}>
                  {art.name}
                </div>
              </button>
            ))}
          </div>
        </section>
      ) : (
        <>
          {hero ? (
            <section
              className="relative rounded-3xl overflow-hidden border min-h-[220px] sm:min-h-[290px] flex items-end"
              style={{ borderColor: 'var(--mp-border)', backgroundColor: 'var(--mp-surface)' }}
            >
              {(hero.backdrop_url || hero.poster_url) ? (
                <img
                  src={hero.backdrop_url || hero.poster_url || ''}
                  alt={hero.title}
                  fetchPriority="high"
                  className="absolute inset-0 w-full h-full object-cover"
                />
              ) : null}
              <div
                className="absolute inset-0"
                style={{
                  background:
                    'linear-gradient(to top, rgba(11,14,19,0.95) 8%, rgba(11,14,19,0.58) 54%, rgba(11,14,19,0.2))',
                }}
              />
              <div className="relative p-4 sm:p-6 max-w-xl space-y-2">
                <div className="flex items-center gap-2 text-xs tabular-nums" style={{ color: '#e2e8f0' }}>
                  <span className="px-2 py-0.5 rounded-full font-semibold" style={{ backgroundColor: 'rgba(245,185,66,0.2)', color: '#f5b942' }}>
                    В тренде
                  </span>
                  {hero.rating ? <span style={{ color: '#f5b942' }}>★ {hero.rating.toFixed(1)}</span> : null}
                  <span>{hero.year ?? ''}</span>
                  <span>{hero.media_type === 'tv' ? 'Сериал' : 'Фильм'}</span>
                </div>
                <h1 className="text-xl sm:text-3xl font-semibold leading-tight text-white">
                  {hero.title}
                </h1>
                {hero.overview ? (
                  <p className="text-xs sm:text-sm line-clamp-2 text-slate-300 max-w-prose">
                    {hero.overview}
                  </p>
                ) : null}
                <div className="pt-1">
                  <button
                    type="button"
                    onClick={() => onSelectTitle(hero)}
                    className="inline-flex items-center gap-2 px-4 py-2 rounded-xl text-xs sm:text-sm font-semibold cursor-pointer"
                    style={{ backgroundColor: '#38bdf8', color: '#061824' }}
                  >
                    <PlayIcon className="w-4 h-4" />
                    Выбрать качество / смотреть
                  </button>
                </div>
              </div>
            </section>
          ) : null}

          {trendingItems.length > 1 ? (
            <ScrollableShelf
              title={SHELF_TITLES.trending}
              shelfClass="mp-poster-shelf"
              onShowAll={() => setSection('trending')}
            >
              {trendingItems.slice(1).map((item) => (
                <PosterCard key={`${item.media_type}-${item.tmdb_id}`} item={item} onSelect={onSelectTitle} eager />
              ))}
              {media.trending.page < media.trending.totalPages ? (
                <LoadMoreShelfCard
                  loading={media.trending.loadingMore}
                  onClick={() => void loadMore('trending')}
                />
              ) : null}
            </ScrollableShelf>
          ) : null}

          {media.movies.items.length > 0 ? (
            <ScrollableShelf
              title={SHELF_TITLES.movies}
              shelfClass="mp-poster-shelf"
              onShowAll={() => setSection('movies')}
            >
              {media.movies.items.map((item) => (
                <PosterCard key={`${item.media_type}-${item.tmdb_id}`} item={item} onSelect={onSelectTitle} />
              ))}
              {media.movies.page < media.movies.totalPages ? (
                <LoadMoreShelfCard
                  loading={media.movies.loadingMore}
                  onClick={() => void loadMore('movies')}
                />
              ) : null}
            </ScrollableShelf>
          ) : null}

          {media.tv.items.length > 0 ? (
            <ScrollableShelf
              title={SHELF_TITLES.tv}
              shelfClass="mp-poster-shelf"
              onShowAll={() => setSection('tv')}
            >
              {media.tv.items.map((item) => (
                <PosterCard key={`${item.media_type}-${item.tmdb_id}`} item={item} onSelect={onSelectTitle} />
              ))}
              {media.tv.page < media.tv.totalPages ? (
                <LoadMoreShelfCard
                  loading={media.tv.loadingMore}
                  onClick={() => void loadMore('tv')}
                />
              ) : null}
            </ScrollableShelf>
          ) : null}

          {music.length > 0 ? (
            <ScrollableShelf
              title="Популярные исполнители"
              shelfClass="flex gap-3 overflow-x-auto mp-h-scroll pb-1"
              onShowAll={() => setSection('music')}
            >
              {music.map((art) => (
                <button
                  key={art.deezer_id ?? art.name}
                  type="button"
                  onClick={() => onSearchArtist(art.name)}
                  className="shrink-0 w-24 text-center space-y-1.5 cursor-pointer bg-transparent border-0 p-0"
                >
                  <div
                    className="w-20 h-20 mx-auto rounded-full overflow-hidden border"
                    style={{ borderColor: 'var(--mp-border)', backgroundColor: 'var(--mp-surface-2)' }}
                  >
                    {art.picture_url ? (
                      <img src={art.picture_url} alt={art.name} loading="lazy" className="w-full h-full object-cover" />
                    ) : null}
                  </div>
                  <div className="text-[11.5px] font-medium truncate" style={{ color: 'var(--mp-text)' }}>
                    {art.name}
                  </div>
                </button>
              ))}
            </ScrollableShelf>
          ) : null}
        </>
      )}
    </div>
  );
}

function LoadMoreShelfCard({ loading, onClick }: { loading: boolean; onClick: () => void }) {
  return (
    <button
      type="button"
      onClick={onClick}
      disabled={loading}
      className="mp-card w-full aspect-[2/3] rounded-2xl flex flex-col items-center justify-center gap-1.5 text-sm font-medium cursor-pointer disabled:opacity-60"
      style={{ color: 'var(--mp-sky)' }}
    >
      <span className="text-xl leading-none" aria-hidden="true">→</span>
      <span>{loading ? 'Загрузка…' : 'Ещё'}</span>
    </button>
  );
}

function ScrollableShelf({
  title,
  shelfClass,
  onShowAll,
  children,
}: {
  title: string;
  shelfClass: string;
  onShowAll: () => void;
  children: ReactNode;
}) {
  const scrollerRef = useRef<HTMLDivElement | null>(null);
  const dragRef = useRef<{ active: boolean; startX: number; startLeft: number; moved: boolean }>({
    active: false,
    startX: 0,
    startLeft: 0,
    moved: false,
  });
  const [dragging, setDragging] = useState(false);
  const [canLeft, setCanLeft] = useState(false);
  const [canRight, setCanRight] = useState(true);

  const updateArrows = useCallback(() => {
    const el = scrollerRef.current;
    if (!el) return;
    setCanLeft(el.scrollLeft > 4);
    setCanRight(el.scrollLeft + el.clientWidth < el.scrollWidth - 4);
  }, []);

  useEffect(() => {
    const el = scrollerRef.current;
    if (!el) return;
    updateArrows();
    el.addEventListener('scroll', updateArrows, { passive: true });
    let ro: ResizeObserver | null = null;
    if (typeof ResizeObserver !== 'undefined') {
      ro = new ResizeObserver(updateArrows);
      ro.observe(el);
    }
    return () => {
      el.removeEventListener('scroll', updateArrows);
      ro?.disconnect();
    };
  }, [updateArrows, children]);

  const scrollByStep = (dir: -1 | 1) => {
    const el = scrollerRef.current;
    if (!el) return;
    const step = Math.max(280, Math.round(el.clientWidth * 0.8));
    el.scrollBy({ left: dir * step, behavior: 'smooth' });
  };

  const handlePointerDown = (e: ReactPointerEvent<HTMLDivElement>) => {
    if (e.pointerType !== 'mouse' || e.button !== 0) return;
    const el = scrollerRef.current;
    if (!el) return;
    dragRef.current = { active: true, startX: e.clientX, startLeft: el.scrollLeft, moved: false };
    setDragging(true);
  };

  const handlePointerMove = (e: ReactPointerEvent<HTMLDivElement>) => {
    if (!dragRef.current.active) return;
    const el = scrollerRef.current;
    if (!el) return;
    const dx = e.clientX - dragRef.current.startX;
    if (Math.abs(dx) > 6) {
      dragRef.current.moved = true;
    }
    if (dragRef.current.moved) {
      el.scrollLeft = dragRef.current.startLeft - dx;
    }
  };

  const endDrag = () => {
    if (!dragRef.current.active) return;
    dragRef.current.active = false;
    setDragging(false);
    if (dragRef.current.moved) {
      window.setTimeout(() => {
        dragRef.current.moved = false;
      }, 0);
    }
  };

  const handleClickCapture = (e: ReactMouseEvent<HTMLDivElement>) => {
    if (dragRef.current.moved) {
      e.preventDefault();
      e.stopPropagation();
      dragRef.current.moved = false;
    }
  };

  return (
    <section className="space-y-3">
      <div className="flex items-center justify-between gap-2">
        <h2 className="text-base font-semibold">{title}</h2>
        <div className="flex items-center gap-1.5">
          <div className="hidden sm:flex items-center gap-1">
            <button
              type="button"
              onClick={() => scrollByStep(-1)}
              disabled={!canLeft}
              aria-label={`Листать «${title}» влево`}
              className="w-7 h-7 rounded-lg border flex items-center justify-center text-base leading-none cursor-pointer disabled:opacity-35 disabled:cursor-default"
              style={{
                backgroundColor: 'var(--mp-surface)',
                borderColor: 'var(--mp-border)',
                color: 'var(--mp-text)',
              }}
            >
              ‹
            </button>
            <button
              type="button"
              onClick={() => scrollByStep(1)}
              disabled={!canRight}
              aria-label={`Листать «${title}» вправо`}
              className="w-7 h-7 rounded-lg border flex items-center justify-center text-base leading-none cursor-pointer disabled:opacity-35 disabled:cursor-default"
              style={{
                backgroundColor: 'var(--mp-surface)',
                borderColor: 'var(--mp-border)',
                color: 'var(--mp-text)',
              }}
            >
              ›
            </button>
          </div>
          <button
            type="button"
            onClick={onShowAll}
            className="px-2.5 py-1 rounded-lg text-xs font-medium cursor-pointer border-0 bg-transparent"
            style={{ color: 'var(--mp-sky)' }}
          >
            Все ›
          </button>
        </div>
      </div>

      <div
        ref={scrollerRef}
        className={`${shelfClass} mp-drag-scroll${dragging ? ' is-dragging' : ''}`}
        onPointerDown={handlePointerDown}
        onPointerMove={handlePointerMove}
        onPointerUp={endDrag}
        onPointerCancel={endDrag}
        onPointerLeave={endDrag}
        onClickCapture={handleClickCapture}
      >
        {children}
      </div>
    </section>
  );
}
