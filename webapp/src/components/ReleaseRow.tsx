import { formatBytes } from '../lib/format';
import type { ReleaseCandidate } from '../types/media';
import { DownloadIcon, PlayIcon } from './Icons';

interface ReleaseRowProps {
  release: ReleaseCandidate;
  busyKey: string | null;
  onGrab: (release: ReleaseCandidate) => void;
  onStream: (release: ReleaseCandidate) => void;
}

export function ReleaseRow({ release, busyKey, onGrab, onStream }: ReleaseRowProps) {
  const grabbing = busyKey === `grab:${release.token}`;
  const streaming = busyKey === `ts:${release.token}`;
  const resTag = release.resolution || release.source || '';

  return (
    <div
      className="mp-subcard rounded-2xl p-3 flex flex-col gap-2"
      style={release.rejected ? { opacity: 0.72 } : undefined}
    >
      <div className="flex flex-wrap items-center gap-1.5 text-[11px] font-semibold tabular-nums">
        {resTag ? (
          <span
            className="px-2 py-0.5 rounded-md"
            style={{
              backgroundColor: resTag.includes('2160') ? 'var(--mp-amber-soft)' : 'var(--mp-sky-soft)',
              color: resTag.includes('2160') ? 'var(--mp-amber)' : 'var(--mp-sky)',
            }}
          >
            {resTag}
          </span>
        ) : null}
        {release.hdr ? (
          <span className="px-2 py-0.5 rounded-md" style={{ backgroundColor: 'var(--mp-amber-soft)', color: 'var(--mp-amber)' }}>
            {release.hdr}
          </span>
        ) : null}
        {release.codec ? (
          <span className="px-2 py-0.5 rounded-md" style={{ backgroundColor: 'var(--mp-surface)', color: 'var(--mp-muted)' }}>
            {release.codec}
          </span>
        ) : null}
        {release.is_season_pack ? (
          <span className="px-2 py-0.5 rounded-md" style={{ backgroundColor: 'var(--mp-ok-soft)', color: 'var(--mp-ok)' }}>
            Пак сезона
          </span>
        ) : null}
        <span className="ml-auto text-[11px] font-medium" style={{ color: 'var(--mp-muted)' }}>
          {release.indexer}
        </span>
      </div>

      <div className="text-[12.5px] leading-snug break-words font-medium" style={{ color: 'var(--mp-text)' }}>
        {release.title}
      </div>

      <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-[11.5px] tabular-nums" style={{ color: 'var(--mp-muted)' }}>
        <span>{formatBytes(release.size_bytes)}</span>
        <span style={{ color: (release.seeders ?? 0) > 0 ? 'var(--mp-ok)' : 'var(--mp-err)' }}>
          ▲ {release.seeders ?? 0} сидов
        </span>
        {release.audio_tags.length > 0 ? (
          <span style={{ color: 'var(--mp-text)' }}>🎧 {release.audio_tags.slice(0, 3).join(', ')}</span>
        ) : null}
        {release.sub_tags.length > 0 ? <span>💬 {release.sub_tags.join(', ')}</span> : null}
      </div>

      {release.rejected && release.rejections.length > 0 ? (
        <div className="text-[11px]" style={{ color: 'var(--mp-err)' }}>
          {release.rejections.join('; ')}
        </div>
      ) : null}

      <div className="flex items-center gap-2 pt-0.5">
        <button
          type="button"
          disabled={grabbing || streaming}
          onClick={() => onGrab(release)}
          className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl text-xs font-semibold cursor-pointer disabled:opacity-60"
          style={{ backgroundColor: 'var(--mp-sky)', color: '#061824' }}
        >
          <DownloadIcon className="w-3.5 h-3.5" />
          {grabbing ? 'Отправка…' : 'Скачать'}
        </button>
        {release.has_link ? (
          <button
            type="button"
            disabled={grabbing || streaming}
            onClick={() => onStream(release)}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl text-xs font-semibold cursor-pointer border disabled:opacity-60"
            style={{
              backgroundColor: 'var(--mp-ok-soft)',
              borderColor: 'rgba(52, 211, 153, 0.35)',
              color: 'var(--mp-ok)',
            }}
          >
            <PlayIcon className="w-3.5 h-3.5" />
            {streaming ? 'Готовлю…' : 'Смотреть сейчас'}
          </button>
        ) : null}
      </div>
    </div>
  );
}
