import { useCallback, useEffect, useState } from 'react';
import { captureTokenFromURL, fetchMe } from './api/client';
import { BellIcon, DiscoverIcon, DownloadIcon, RefreshIcon, SearchIcon } from './components/Icons';
import { TitleDialog } from './components/TitleDialog';
import { DiscoverTab } from './tabs/DiscoverTab';
import { DownloadsTab } from './tabs/DownloadsTab';
import { NotificationsTab } from './tabs/NotificationsTab';
import { SearchTab } from './tabs/SearchTab';
import type { MediaItem, MediaTab } from './types/media';

const THEME_KEY = 'mp_theme';

function readStartParam(): string {
  const fromTG = window.Telegram?.WebApp?.initDataUnsafe?.start_param?.trim();
  if (fromTG) return fromTG;
  try {
    return new URLSearchParams(window.location.search).get('tgWebAppStartParam')?.trim() ?? '';
  } catch {
    return '';
  }
}

function initialTab(): MediaTab {
  const sp = readStartParam();
  if (sp === 'search' || sp === 'downloads' || sp === 'notifications' || sp === 'discover') {
    return sp;
  }
  return 'discover';
}

function initialTheme(): 'dark' | 'light' {
  try {
    const saved = window.localStorage.getItem(THEME_KEY);
    if (saved === 'dark' || saved === 'light') return saved;
  } catch {
    // Ignore
  }
  return window.Telegram?.WebApp?.colorScheme === 'light' ? 'light' : 'dark';
}

export default function App() {
  const [tab, setTab] = useState<MediaTab>(initialTab);
  const [theme, setTheme] = useState<'dark' | 'light'>(initialTheme);
  const [selectedTitle, setSelectedTitle] = useState<MediaItem | null>(null);
  const [searchSeed, setSearchSeed] = useState<{ q: string; scope: 'all' | 'music' }>({ q: '', scope: 'all' });
  const [refreshKey, setRefreshKey] = useState(0);
  const [activeDownloads, setActiveDownloads] = useState(0);
  const [toast, setToast] = useState('');
  const [authError, setAuthError] = useState('');

  const showToast = useCallback((msg: string) => {
    setToast(msg);
    window.setTimeout(() => {
      setToast((curr) => (curr === msg ? '' : curr));
    }, 2800);
  }, []);

  useEffect(() => {
    captureTokenFromURL();
    window.Telegram?.WebApp?.ready?.();
    window.Telegram?.WebApp?.expand?.();

    const sp = readStartParam();
    if (sp.startsWith('movie_') || sp.startsWith('tv_')) {
      const [mt, idStr] = sp.split('_');
      const id = Number(idStr);
      if ((mt === 'movie' || mt === 'tv') && id > 0) {
        setSelectedTitle({
          tmdb_id: id,
          media_type: mt,
          title: 'Загрузка…',
          status: 'none',
        });
      }
    }

    fetchMe().catch((e: Error) => {
      if (e.message.includes('401') || e.message.includes('unauthorized')) {
        setAuthError('Откройте приложение через Telegram-бота @homedashboardanex_bot.');
      }
    });
  }, []);

  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    const meta = document.querySelector('meta[name="color-scheme"]');
    if (meta) meta.setAttribute('content', theme);
    try {
      window.localStorage.setItem(THEME_KEY, theme);
    } catch {
      // Ignore
    }
  }, [theme]);

  const handleSearchArtist = useCallback((name: string) => {
    setSearchSeed({ q: name, scope: 'music' });
    setTab('search');
  }, []);

  const tabs: { key: MediaTab; label: string; icon: typeof DiscoverIcon }[] = [
    { key: 'discover', label: 'Подборки', icon: DiscoverIcon },
    { key: 'search', label: 'Поиск', icon: SearchIcon },
    { key: 'downloads', label: 'Загрузки', icon: DownloadIcon },
    { key: 'notifications', label: 'События', icon: BellIcon },
  ];

  return (
    <div className="min-h-dvh pb-24 lg:pb-8">
      <header
        className="sticky top-0 z-20 border-b backdrop-blur-md"
        style={{ borderColor: 'var(--mp-border)', backgroundColor: 'var(--mp-header-bg)' }}
      >
        <div className="max-w-[1320px] mx-auto px-4 lg:px-6 py-2.5 flex items-center justify-between gap-3">
          <div className="flex items-center gap-2.5 min-w-0">
            <div
              className="w-8 h-8 rounded-xl flex items-center justify-center shrink-0"
              style={{ background: 'linear-gradient(135deg, #38bdf8, #f5b942)', color: '#061824' }}
            >
              <DiscoverIcon className="w-4 h-4" />
            </div>
            <div className="min-w-0">
              <div className="text-sm font-semibold leading-tight truncate">Медиа-пульт</div>
              <div className="text-[11px] truncate" style={{ color: 'var(--mp-muted)' }}>
                Seerr · *arr · TorrServer · Музыка
              </div>
            </div>
          </div>

          <div className="flex items-center gap-1.5 shrink-0">
            <button
              type="button"
              onClick={() => setTheme((t) => (t === 'dark' ? 'light' : 'dark'))}
              className="mp-subcard px-2.5 py-1.5 rounded-xl text-xs font-medium cursor-pointer"
              title="Переключить тему"
            >
              {theme === 'dark' ? 'Тёмная' : 'Светлая'}
            </button>
            <button
              type="button"
              aria-label="Обновить"
              onClick={() => setRefreshKey((k) => k + 1)}
              className="mp-subcard w-8 h-8 rounded-xl flex items-center justify-center cursor-pointer"
            >
              <RefreshIcon className="w-4 h-4" />
            </button>
          </div>
        </div>
      </header>

      <nav
        aria-label="Разделы медиа-пульта"
        className="fixed bottom-0 inset-x-0 z-20 border-t lg:sticky lg:top-[53px] lg:bottom-auto lg:border-t-0 lg:border-b backdrop-blur-md pb-safe lg:pb-0"
        style={{ borderColor: 'var(--mp-border)', backgroundColor: 'var(--mp-nav-bg)' }}
      >
        <div role="tablist" aria-label="Навигация" className="max-w-[1320px] mx-auto px-2 lg:px-6 grid grid-cols-4 lg:flex lg:items-center lg:gap-1">
          {tabs.map(({ key, label, icon: Icon }) => {
            const active = tab === key;
            return (
              <button
                key={key}
                role="tab"
                type="button"
                aria-selected={active}
                onClick={() => setTab(key)}
                className="relative flex flex-col lg:flex-row items-center justify-center gap-1 lg:gap-2 py-2 lg:py-2.5 lg:px-3.5 text-[11px] lg:text-[13px] font-medium cursor-pointer bg-transparent border-0"
                style={{ color: active ? 'var(--mp-sky)' : 'var(--mp-muted)' }}
              >
                <span className="relative inline-flex">
                  <Icon className="w-5 h-5 lg:w-4 lg:h-4" />
                  {key === 'downloads' && activeDownloads > 0 ? (
                    <span
                      className="absolute -top-1.5 -right-2 min-w-[16px] h-4 px-1 rounded-full text-[10px] font-bold flex items-center justify-center tabular-nums"
                      style={{ backgroundColor: 'var(--mp-sky)', color: '#061824' }}
                    >
                      {activeDownloads}
                    </span>
                  ) : null}
                </span>
                <span>{label}</span>
                {active ? (
                  <span
                    className="hidden lg:block absolute bottom-0 inset-x-2 h-0.5 rounded-full"
                    style={{ backgroundColor: 'var(--mp-sky)' }}
                  />
                ) : null}
              </button>
            );
          })}
        </div>
      </nav>

      <main className="max-w-[1320px] mx-auto px-4 lg:px-6 py-4 sm:py-5">
        {authError ? (
          <div className="mp-card rounded-2xl p-6 text-center text-sm" style={{ color: 'var(--mp-amber)' }}>
            {authError}
          </div>
        ) : null}

        {!authError && tab === 'discover' ? (
          <DiscoverTab
            refreshKey={refreshKey}
            onSelectTitle={setSelectedTitle}
            onSearchArtist={handleSearchArtist}
          />
        ) : null}

        {!authError && tab === 'search' ? (
          <SearchTab
            initialQuery={searchSeed.q}
            initialScope={searchSeed.scope}
            onSelectTitle={setSelectedTitle}
            onToast={showToast}
            onConsumedSeed={() => setSearchSeed({ q: '', scope: 'all' })}
          />
        ) : null}

        {!authError && tab === 'downloads' ? (
          <DownloadsTab onToast={showToast} onActiveCount={setActiveDownloads} />
        ) : null}

        {!authError && tab === 'notifications' ? (
          <NotificationsTab refreshKey={refreshKey} />
        ) : null}
      </main>

      <TitleDialog item={selectedTitle} onClose={() => setSelectedTitle(null)} onToast={showToast} />

      {toast ? (
        <div
          role="status"
          className="fixed left-1/2 -translate-x-1/2 bottom-20 lg:bottom-6 z-50 px-4 py-2 rounded-2xl text-xs font-semibold shadow-xl border"
          style={{ backgroundColor: 'var(--mp-surface)', borderColor: 'var(--mp-border)', color: 'var(--mp-text)' }}
        >
          {toast}
        </div>
      ) : null}
    </div>
  );
}
