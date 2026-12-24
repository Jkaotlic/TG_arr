export type MediaTab = 'discover' | 'search' | 'downloads' | 'notifications';

export type MediaStatus = 'available' | 'partial' | 'processing' | 'pending' | 'none';

export interface MediaItem {
  tmdb_id: number;
  media_type: 'movie' | 'tv';
  title: string;
  original_title?: string;
  overview?: string;
  year?: number | null;
  rating?: number | null;
  poster_url?: string | null;
  backdrop_url?: string | null;
  status: MediaStatus;
}

export interface SeasonInfo {
  season_number: number;
  name: string;
  episode_count: number;
  air_date?: string;
}

export interface QualityProfile {
  id: number;
  name: string;
}

export interface TitleDetails extends MediaItem {
  runtime?: number | null;
  genres: string[];
  arr_id?: number | null;
  emby_url?: string | null;
  seasons: SeasonInfo[];
  profiles: QualityProfile[];
  default_profile_id?: number | null;
  server_id?: number | null;
  default_root_folder?: string | null;
}

export interface ReleaseCandidate {
  token: string;
  guid: string;
  title: string;
  indexer: string;
  size_bytes: number;
  seeders?: number | null;
  leechers?: number | null;
  resolution: string;
  source: string;
  codec: string;
  hdr: string;
  audio_tags: string[];
  sub_tags: string[];
  score: number;
  custom_format_score: number;
  rejected: boolean;
  rejections: string[];
  is_season_pack: boolean;
  protocol: string;
  origin: 'arr' | 'prowlarr';
  has_link: boolean;
  arr_id?: number | null;
}

export interface TrendingArtist {
  name: string;
  deezer_id?: number;
  picture_url?: string | null;
  fans?: number | null;
}

export interface MusicArtist {
  token: string;
  name: string;
  foreign_artist_id?: string;
  lidarr_id?: number | null;
  in_navidrome: boolean;
  poster_url?: string | null;
}

export interface SlskdItem {
  token: string;
  username: string;
  title: string;
  track_count: number;
  size_bytes: number;
  extension: string;
  bitrate?: number | null;
  has_free_slot: boolean;
  queue_length: number;
}

export interface QBitTorrent {
  hash: string;
  name: string;
  size: number;
  progress: number;
  download_speed: number;
  upload_speed: number;
  eta?: number | null;
  state: string;
  category: string;
  seeds: number;
  peers: number;
}

export interface TorrServerItem {
  hash: string;
  title: string;
  size: number;
  stat_string: string;
  stream_url?: string | null;
}

export interface SlskdTransfer {
  id: string;
  username: string;
  filename: string;
  state: string;
  size: number;
  transferred: number;
  average_speed: number;
}

export interface DownloadsResponse {
  ok: boolean;
  qbittorrent: {
    enabled: boolean;
    dl_speed: number;
    up_speed: number;
    alt_speed: boolean;
    torrents: QBitTorrent[];
    error?: string;
  };
  torrserver: {
    enabled: boolean;
    cache_size: number;
    total_size: number;
    version?: string;
    torrents: TorrServerItem[];
    error?: string;
  };
  slskd: {
    enabled: boolean;
    transfers: SlskdTransfer[];
    error?: string;
  };
}

export interface NotificationItem {
  id: string;
  kind: string;
  title: string;
  detail: string;
  url?: string;
  created_at: string;
}

export interface SearchResponse {
  ok: boolean;
  query: string;
  titles: MediaItem[];
  artists: MusicArtist[];
  slskd: SlskdItem[];
  releases: ReleaseCandidate[];
}

export interface Capabilities {
  seerr: boolean;
  torrserver: boolean;
  qbittorrent: boolean;
  music: boolean;
  emby: boolean;
  navidrome: boolean;
}
