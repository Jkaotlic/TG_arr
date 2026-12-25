import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import App from '../App';

function jsonRes(body: unknown, status = 200) {
  return {
    ok: status >= 200 && status < 300,
    status,
    json: async () => body,
  };
}

describe('TG_arr Media Mini App', () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    window.localStorage.clear();
    window.sessionStorage.clear();
    window.Telegram = undefined;
    window.history.replaceState({}, '', '/mediaapp/');

    // jsdom lacks HTMLDialogElement.showModal/close
    HTMLDialogElement.prototype.showModal = function (this: HTMLDialogElement) {
      this.open = true;
    };
    HTMLDialogElement.prototype.close = function (this: HTMLDialogElement) {
      this.open = false;
      this.dispatchEvent(new Event('close'));
    };
  });

  it('renders discover hero spotlight, shelves, and opens TitleDialog with release picker and TorrServer', async () => {
    const fetchMock = vi.fn().mockImplementation(async (url: string) => {
      if (url.endsWith('/me')) {
        return jsonRes({ ok: true, user: { id: 1, first_name: 'Anex' }, capabilities: { seerr: true } });
      }
      if (url.includes('/discover?kind=trending')) {
        return jsonRes({
          ok: true,
          items: [
            {
              tmdb_id: 438631,
              media_type: 'movie',
              title: 'Дюна',
              year: 2021,
              rating: 8.2,
              overview: 'Пустынная планета Арракис.',
              poster_url: '/mediaapp/api/img/w342/dune.jpg',
              backdrop_url: '/mediaapp/api/img/w780/dune_bg.jpg',
              status: 'available',
            },
            {
              tmdb_id: 693134,
              media_type: 'movie',
              title: 'Дюна: Часть вторая',
              year: 2024,
              rating: 8.5,
              poster_url: '/mediaapp/api/img/w342/dune2.jpg',
              status: 'none',
            },
          ],
        });
      }
      if (url.includes('/discover?kind=movies')) return jsonRes({ ok: true, items: [] });
      if (url.includes('/discover?kind=tv')) return jsonRes({ ok: true, items: [] });
      if (url.includes('/discover?kind=music')) return jsonRes({ ok: true, items: [] });
      if (url.endsWith('/title/movie/438631')) {
        return jsonRes({
          ok: true,
          tmdb_id: 438631,
          media_type: 'movie',
          title: 'Дюна',
          year: 2021,
          runtime: 155,
          rating: 8.2,
          overview: 'Пустынная планета Арракис.',
          genres: ['Фантастика'],
          status: 'available',
          seasons: [],
          profiles: [{ id: 6, name: '4k/1080p' }],
          default_profile_id: 6,
          emby_url: 'https://emby.example.com/item/1',
        });
      }
      if (url.includes('/title/movie/438631/releases')) {
        return jsonRes({
          ok: true,
          source: 'arr',
          releases: [
            {
              token: 'rel1',
              guid: 'g1',
              title: 'Dune.2021.2160p.DV.HDR.Rus.MVO',
              indexer: 'RuTracker',
              size_bytes: 18 * 1024 ** 3,
              seeders: 145,
              resolution: '2160p',
              source: 'WEB-DL',
              codec: 'HEVC',
              hdr: 'DV HDR',
              audio_tags: ['MVO', 'Atmos'],
              sub_tags: ['RusSub'],
              score: 95,
              custom_format_score: 0,
              rejected: false,
              rejections: [],
              is_season_pack: false,
              protocol: 'torrent',
              origin: 'arr',
              has_link: true,
            },
          ],
        });
      }
      if (url.endsWith('/torrserver/add')) {
        return jsonRes({
          ok: true,
          hash: 'abc',
          title: 'Дюна',
          metadata_ready: true,
          stream_url: 'http://127.0.0.1:8090/stream/dune.mkv',
          emby_synced: true,
        });
      }
      return jsonRes({ ok: true });
    });
    vi.stubGlobal('fetch', fetchMock);

    render(<App />);
    expect(await screen.findByText('Дюна')).toBeInTheDocument();
    expect(screen.getByText('Дюна: Часть вторая')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: /Выбрать качество \/ смотреть/i }));
    expect(await screen.findByRole('button', { name: 'Смотреть в Emby' })).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Показать раздачи' }));
    expect(await screen.findByText(/Dune\.2021\.2160p\.DV\.HDR\.Rus\.MVO/)).toBeInTheDocument();
    expect(screen.getByText(/145 сидов/)).toBeInTheDocument();
    expect(screen.getByText(/MVO, Atmos/)).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Смотреть сейчас' }));
    expect(await screen.findByText(/Поток готов в TorrServer/)).toBeInTheDocument();
  });

  it('supports Search (music + titles), live Downloads controls, and Notifications filtering', async () => {
    const fetchMock = vi.fn().mockImplementation(async (url: string) => {
      if (url.endsWith('/me')) return jsonRes({ ok: true, user: { id: 1, first_name: 'Anex' }, capabilities: {} });
      if (url.includes('/discover')) return jsonRes({ ok: true, items: [] });
      if (url.includes('/search?q=Radiohead')) {
        return jsonRes({
          ok: true,
          query: 'Radiohead',
          titles: [],
          artists: [{ token: 'a1', name: 'Radiohead', in_navidrome: true }],
          slskd: [],
          releases: [],
        });
      }
      if (url.endsWith('/downloads')) {
        return jsonRes({
          ok: true,
          qbittorrent: {
            enabled: true,
            dl_speed: 12 * 1024 * 1024,
            up_speed: 1024 * 1024,
            alt_speed: false,
            torrents: [{
              hash: 'h1',
              name: 'Andor.S02.2160p',
              size: 10 * 1024 ** 3,
              progress: 0.425,
              download_speed: 12 * 1024 * 1024,
              upload_speed: 0,
              eta: 600,
              state: 'downloading',
              category: 'tv-sonarr',
              seeds: 33,
              peers: 5,
            }],
          },
          torrserver: { enabled: true, cache_size: 512 * 1024 ** 2, total_size: 2048, torrents: [] },
          slskd: { enabled: false, transfers: [] },
        });
      }
      if (url.endsWith('/downloads/action')) return jsonRes({ ok: true });
      if (url.includes('/notifications?kind=all')) {
        return jsonRes({
          ok: true,
          items: [
            { id: 'n1', kind: 'library', title: 'Proxies — в библиотеке', detail: '4K HDR', created_at: new Date().toISOString() },
          ],
        });
      }
      return jsonRes({ ok: true });
    });
    vi.stubGlobal('fetch', fetchMock);

    render(<App />);
    fireEvent.click(screen.getByRole('tab', { name: 'Поиск' }));
    fireEvent.change(screen.getByPlaceholderText(/Фильм, сериал/), { target: { value: 'Radiohead' } });
    fireEvent.click(screen.getByRole('button', { name: 'Найти' }));
    expect(await screen.findByText('Radiohead')).toBeInTheDocument();
    expect(screen.getByText('В Navidrome')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('tab', { name: 'Загрузки' }));
    expect(await screen.findByText('Andor.S02.2160p')).toBeInTheDocument();
    expect(screen.getByText('42.5%')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Пауза' }));
    await waitFor(() => {
      expect(fetchMock).toHaveBeenCalledWith(
        '/mediaapp/api/downloads/action',
        expect.objectContaining({ method: 'POST', body: JSON.stringify({ action: 'pause', hash: 'h1' }) }),
      );
    });

    fireEvent.click(screen.getByRole('tab', { name: 'События' }));
    expect(await screen.findByText('Proxies — в библиотеке')).toBeInTheDocument();
  });

  it('opens Downloads tab from Telegram startapp param', async () => {
    window.Telegram = { WebApp: { initDataUnsafe: { start_param: 'downloads' } } };
    vi.stubGlobal('fetch', vi.fn().mockImplementation(async (url: string) => {
      if (url.endsWith('/me')) return jsonRes({ ok: true, user: { id: 1, first_name: 'Anex' }, capabilities: {} });
      if (url.endsWith('/downloads')) {
        return jsonRes({
          ok: true,
          qbittorrent: { enabled: true, dl_speed: 0, up_speed: 0, alt_speed: false, torrents: [] },
          torrserver: { enabled: false, cache_size: 0, total_size: 0, torrents: [] },
          slskd: { enabled: false, transfers: [] },
        });
      }
      return jsonRes({ ok: true });
    }));

    render(<App />);
    expect(await screen.findByText('Активных торрентов в qBittorrent нет.')).toBeInTheDocument();
    expect(screen.getByRole('tab', { name: 'Загрузки' })).toHaveAttribute('aria-selected', 'true');
  });

  it('supports desktop shelf arrows, full grid view, and load-more pagination in Discover', async () => {
    const fetchMock = vi.fn().mockImplementation(async (url: string) => {
      if (url.endsWith('/me')) return jsonRes({ ok: true, user: { id: 1, first_name: 'Anex' }, capabilities: { seerr: true } });
      if (url.includes('/discover?kind=trending&page=1')) return jsonRes({ ok: true, page: 1, total_pages: 1, items: [] });
      if (url.includes('/discover?kind=tv&page=1')) return jsonRes({ ok: true, page: 1, total_pages: 1, items: [] });
      if (url.includes('/discover?kind=music&page=1')) return jsonRes({ ok: true, page: 1, total_pages: 1, items: [] });
      if (url.includes('/discover?kind=movies&page=1')) {
        return jsonRes({
          ok: true,
          page: 1,
          total_pages: 2,
          items: [
            {
              tmdb_id: 101,
              media_type: 'movie',
              title: 'Фильм страница 1',
              year: 2025,
              poster_url: '/mediaapp/api/img/w342/m1.jpg',
              status: 'none',
            },
          ],
        });
      }
      if (url.includes('/discover?kind=movies&page=2')) {
        return jsonRes({
          ok: true,
          page: 2,
          total_pages: 2,
          items: [
            {
              tmdb_id: 101,
              media_type: 'movie',
              title: 'Фильм страница 1',
              year: 2025,
              poster_url: '/mediaapp/api/img/w342/m1.jpg',
              status: 'none',
            },
            {
              tmdb_id: 102,
              media_type: 'movie',
              title: 'Фильм страница 2',
              year: 2026,
              poster_url: '/mediaapp/api/img/w342/m2.jpg',
              status: 'none',
            },
          ],
        });
      }
      return jsonRes({ ok: true });
    });
    vi.stubGlobal('fetch', fetchMock);

    render(<App />);
    expect(await screen.findByText('Фильм страница 1')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Листать «Топ фильмы» влево' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Листать «Топ фильмы» вправо' })).toBeInTheDocument();

    fireEvent.click(screen.getByRole('tab', { name: 'Фильмы' }));
    expect(await screen.findByText('Показано 1 · стр. 1 из 2')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Показать ещё' }));
    expect(await screen.findByText('Фильм страница 2')).toBeInTheDocument();
    expect(screen.getByText('Показано 2 · стр. 2 из 2')).toBeInTheDocument();
    expect(screen.getAllByText('Фильм страница 1')).toHaveLength(1);
    expect(fetchMock).toHaveBeenCalledWith(
      '/mediaapp/api/discover?kind=movies&page=2',
      expect.any(Object),
    );
  });
});
