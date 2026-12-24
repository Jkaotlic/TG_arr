import type { MediaItem } from '../types/media';
import { statusLabel } from '../lib/format';

interface PosterCardProps {
  item: MediaItem;
  onSelect: (item: MediaItem) => void;
  eager?: boolean;
}

export function PosterCard({ item, onSelect, eager = false }: PosterCardProps) {
  const badge = statusLabel(item.status);
  const badgeStyle =
    badge?.tone === 'ok'
      ? { backgroundColor: 'rgba(16, 185, 129, 0.92)', color: '#06281c' }
      : badge?.tone === 'sky'
        ? { backgroundColor: 'rgba(56, 189, 248, 0.92)', color: '#072434' }
        : { backgroundColor: 'rgba(245, 185, 66, 0.94)', color: '#2b1c03' };

  return (
    <button
      type="button"
      onClick={() => onSelect(item)}
      className="group text-left cursor-pointer rounded-2xl overflow-hidden flex flex-col gap-1.5 bg-transparent border-0 p-0 focus-visible:outline-offset-4"
    >
      <div
        className="relative w-full aspect-[2/3] rounded-2xl overflow-hidden border"
        style={{ borderColor: 'var(--mp-border)', backgroundColor: 'var(--mp-surface-2)' }}
      >
        {item.poster_url ? (
          <img
            src={item.poster_url}
            alt={item.title}
            loading={eager ? 'eager' : 'lazy'}
            decoding="async"
            className="w-full h-full object-cover transition-transform duration-300 group-hover:scale-[1.03]"
          />
        ) : (
          <div className="w-full h-full flex items-center justify-center p-3 text-center text-xs" style={{ color: 'var(--mp-muted)' }}>
            {item.title}
          </div>
        )}
        <div
          className="absolute inset-x-0 bottom-0 h-16 pointer-events-none"
          style={{ background: 'linear-gradient(to top, rgba(10,13,18,0.82), transparent)' }}
        />
        {item.rating ? (
          <span
            className="absolute top-2 left-2 px-1.5 py-0.5 rounded-lg text-[11px] font-semibold tabular-nums"
            style={{ backgroundColor: 'rgba(15, 18, 23, 0.8)', color: '#f5b942' }}
          >
            ★ {item.rating.toFixed(1)}
          </span>
        ) : null}
        {badge ? (
          <span
            className="absolute bottom-2 left-2 px-2 py-0.5 rounded-full text-[10px] font-semibold"
            style={badgeStyle}
          >
            {badge.text}
          </span>
        ) : null}
      </div>
      <div className="px-0.5 min-w-0">
        <div className="text-[13px] font-medium leading-snug truncate" style={{ color: 'var(--mp-text)' }}>
          {item.title}
        </div>
        <div className="text-[11px] tabular-nums" style={{ color: 'var(--mp-muted)' }}>
          {item.year ?? '—'} · {item.media_type === 'tv' ? 'Сериал' : 'Фильм'}
        </div>
      </div>
    </button>
  );
}
