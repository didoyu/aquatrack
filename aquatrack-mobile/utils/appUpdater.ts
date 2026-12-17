import axios, { isAxiosError } from 'axios';
import { NativeEventEmitter, NativeModules, Platform } from 'react-native';

export const GITHUB_REPO = 'didoyu/aquatrack';
export const RELEASES_PAGE_URL = `https://github.com/${GITHUB_REPO}/releases`;
export const RELEASES_API_URL = `https://api.github.com/repos/${GITHUB_REPO}/releases/latest`;

export type GitHubReleaseAsset = {
  name?: string;
  size?: number;
  browser_download_url?: string;
};

export type GitHubReleasePayload = {
  tag_name?: string;
  name?: string;
  body?: string;
  html_url?: string;
  published_at?: string;
  assets?: GitHubReleaseAsset[];
};

export type ReleaseInfo = {
  version: string;
  tagName: string;
  title: string;
  notes: string;
  publishedAt: string | null;
  releaseUrl: string;
  apkName: string | null;
  apkUrl: string | null;
  apkSize: number | null;
  expectedSha256: string | null;
  isUpdateAvailable: boolean;
};

export type DownloadProgress = {
  received: number;
  total: number;
  progress: number;
};

export type DownloadResult = {
  path: string;
  sha256: string;
  bytes: number;
};

type AquaUpdaterNative = {
  canRequestPackageInstalls(): Promise<boolean>;
  openInstallPermissionSettings(): Promise<boolean>;
  downloadApk(url: string, expectedSha256: string | null): Promise<DownloadResult>;
  installApk(filePath: string): Promise<boolean>;
  addListener(eventName: string): void;
  removeListeners(count: number): void;
};

function getNativeUpdater(): AquaUpdaterNative | null {
  if (Platform.OS !== 'android') return null;
  const mod = NativeModules.AquaUpdater as AquaUpdaterNative | undefined;
  return mod && typeof mod.downloadApk === 'function' ? mod : null;
}

export function hasNativeUpdater(): boolean {
  return getNativeUpdater() !== null;
}

export function normalizeVersion(raw: string): string {
  return raw.trim().replace(/^v/i, '');
}

export function compareVersions(a: string, b: string): number {
  const parse = (value: string) =>
    normalizeVersion(value)
      .split('-')[0]
      .split('.')
      .map((part) => {
        const parsed = Number.parseInt(part, 10);
        return Number.isFinite(parsed) ? parsed : 0;
      });
  const left = parse(a);
  const right = parse(b);
  const length = Math.max(left.length, right.length, 3);
  for (let i = 0; i < length; i += 1) {
    const l = left[i] ?? 0;
    const r = right[i] ?? 0;
    if (l > r) return 1;
    if (l < r) return -1;
  }
  return 0;
}

export function extractSha256(notes: string): string | null {
  const match = /(?:sha-?256|hash)\s*[:=]\s*`?([a-f0-9]{64})`?/i.exec(notes);
  return match ? match[1].toLowerCase() : null;
}

export function formatBytes(bytes: number | null | undefined): string {
  if (!bytes || bytes <= 0) return '';
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(0)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

export function parseLatestRelease(payload: GitHubReleasePayload, currentVersion: string): ReleaseInfo {
  const tagName = (payload.tag_name ?? '').trim();
  const version = normalizeVersion(tagName);
  if (!version) {
    throw new Error('Latest release is missing a version tag.');
  }

  const assets = Array.isArray(payload.assets) ? payload.assets : [];
  const apkAssets = assets.filter(
    (asset) =>
      typeof asset?.name === 'string' &&
      asset.name.toLowerCase().endsWith('.apk') &&
      typeof asset.browser_download_url === 'string' &&
      asset.browser_download_url.startsWith('https://github.com/didoyu/aquatrack/releases/download/'),
  );
  const preferredName = `aquatrack-${version.toLowerCase()}.apk`;
  const chosenApk =
    apkAssets.find((asset) => asset.name?.toLowerCase() === preferredName) ?? apkAssets[0] ?? null;

  const notes = (payload.body ?? '').trim();

  return {
    version,
    tagName,
    title: (payload.name ?? '').trim() || `AquaTrack ${tagName}`,
    notes,
    publishedAt: payload.published_at ?? null,
    releaseUrl: payload.html_url || RELEASES_PAGE_URL,
    apkName: chosenApk?.name ?? null,
    apkUrl: chosenApk?.browser_download_url ?? null,
    apkSize: typeof chosenApk?.size === 'number' ? chosenApk.size : null,
    expectedSha256: extractSha256(notes),
    isUpdateAvailable: compareVersions(version, currentVersion) > 0,
  };
}

export async function checkForUpdate(currentVersion: string): Promise<ReleaseInfo> {
  try {
    const { data } = await axios.get<GitHubReleasePayload>(RELEASES_API_URL, {
      timeout: 15_000,
      headers: { Accept: 'application/vnd.github+json' },
    });
    return parseLatestRelease(data, currentVersion);
  } catch (error) {
    if (isAxiosError(error)) {
      if (error.response?.status === 404) {
        throw new Error('No releases have been published on GitHub yet.');
      }
      if (!error.response) {
        throw new Error('Cannot reach GitHub. Connect to the internet and try again.');
      }
    }
    throw error instanceof Error ? error : new Error('Could not check for updates.');
  }
}

export async function canRequestPackageInstalls(): Promise<boolean> {
  const native = getNativeUpdater();
  if (!native) return false;
  return native.canRequestPackageInstalls();
}

export async function openInstallPermissionSettings(): Promise<void> {
  const native = getNativeUpdater();
  if (!native) return;
  await native.openInstallPermissionSettings();
}

export async function downloadUpdateApk(
  apkUrl: string,
  expectedSha256: string | null,
  onProgress?: (progress: DownloadProgress) => void,
): Promise<DownloadResult> {
  const native = getNativeUpdater();
  if (!native) {
    throw new Error('In-app APK updates are only available in the installed Android app.');
  }
  const emitter = new NativeEventEmitter(native);
  const subscription = emitter.addListener('AquaUpdaterProgress', (event: unknown) => {
    onProgress?.(event as DownloadProgress);
  });
  try {
    return await native.downloadApk(apkUrl, expectedSha256);
  } finally {
    subscription.remove();
  }
}

export async function installDownloadedApk(filePath: string): Promise<'launched' | 'needs_permission'> {
  const native = getNativeUpdater();
  if (!native) {
    throw new Error('In-app APK updates are only available in the installed Android app.');
  }
  try {
    await native.installApk(filePath);
    return 'launched';
  } catch (error) {
    const code = (error as { code?: string } | null)?.code;
    if (code === 'INSTALL_PERMISSION_REQUIRED') {
      return 'needs_permission';
    }
    throw error instanceof Error ? error : new Error('Could not open Android installer.');
  }
}
