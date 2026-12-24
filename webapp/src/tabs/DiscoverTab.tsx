import { useEffect, useState } from 'react';
import { fetchDiscover } from '../api/client';
import { PosterCard } from '../components/PosterCard';
import { PlayIcon } from '../components/Icons';
import type { MediaItem, TrendingArtist } from '../types/media';

interface DiscoverTabProps {
  refreshKey: number;
  onSelectTitle: (item: MediaItem) => void;
  onSearchArtist: (name: string) => void;
}

export function DiscoverTab({ refreshKey, onSelectTitle, onSearchArtist }: DiscoverTabProps) {
  const [trending, setTrending] = useState<MediaItem[]>([]);
  const [movies, setMovies] = useState<MediaItem[]>([]);
  const [tv, setTv] = useState<MediaItem[]>([]);
  const [music, setMusic] = useState<TrendingArtist[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  useEffect(() => {
    let active = true;
    setLoading(true);
    setError('');
    Promise.all([
      fetchDiscover('trending'),
      fetchDiscover('movies'),
      fetchDiscover('tv'),
      fetchDiscover('music').catch(() => ({ items: [] as TrendingArtist[] })),
    ])
      .then(([tr, mv, ser, mu]) => {
        if (!active) return;
        setTrending(tr.items as MediaItem[]);
        setMovies(mv.items as MediaItem[]);
        setTv(ser.items as MediaItem[]);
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

  const hero = trending.find((x) => x.backdrop_url || x.poster_url) ?? trending[0];

  return (
    <div className="space-y-6">
      <p className="sr-only" role="status">
        {loading ? 'Загрузка подборок' : ''}
      </p>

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

          {trending.length > 1 ? (
            <Shelf title="Сейчас в тренде" items={trending.slice(1, 15)} onSelect={onSelectTitle} eager />
          ) : null}
          {movies.length > 0 ? (
            <Shelf title="Топ фильмы" items={movies.slice(0, 15)} onSelect={onSelectTitle} />
          ) : null}
          {tv.length > 0 ? (
            <Shelf title="Топ сериалы" items={tv.slice(0, 15)} onSelect={onSelectTitle} />
          ) : null}

          {music.length > 0 ? (
            <section className="space-y-3">
              <h2 className="text-base font-semibold">Популярные исполнители</h2>
              <div className="flex gap-3 overflow-x-auto pb-1">
                {music.slice(0, 14).map((art) => (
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
              </div>
            </section>
          ) : null}
        </>
      )}
    </div>
  );
}

function Shelf({
  title,
  items,
  onSelect,
  eager = false,
}: {
  title: string;
  items: MediaItem[];
  onSelect: (item: MediaItem) => void;
  eager?: boolean;
}) {
  return (
    <section className="space-y-3">
      <h2 className="text-base font-semibold">{title}</h2>
      <div className="mp-poster-shelf">
        {items.map((item) => (
          <PosterCard key={`${item.media_type}-${item.tmdb_id}`} item={item} onSelect={onSelect} eager={eager} />
        ))}
      </div>
    </section>
  );
}
