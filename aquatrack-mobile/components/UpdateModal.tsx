import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { MaterialCommunityIcons } from '@expo/vector-icons';
import {
  ActivityIndicator,
  AppState,
  Linking,
  Modal,
  Pressable,
  ScrollView,
  StyleSheet,
  Text,
  View,
} from 'react-native';
import { PrimaryButton } from '@/components/ui';
import { useColors } from '@/constants/theme';
import type { AppColors } from '@/constants/theme';
import { APP_VERSION, APP_VERSION_LABEL } from '@/constants/version';
import {
  canRequestPackageInstalls,
  checkForUpdate,
  downloadUpdateApk,
  formatBytes,
  hasNativeUpdater,
  installDownloadedApk,
  openInstallPermissionSettings,
  RELEASES_PAGE_URL,
  type DownloadProgress,
  type ReleaseInfo,
} from '@/utils/appUpdater';

type Props = {
  visible: boolean;
  onClose: () => void;
};

type Stage =
  | 'checking'
  | 'up_to_date'
  | 'available'
  | 'downloading'
  | 'needs_permission'
  | 'ready_to_install'
  | 'error';

export function UpdateModal({ visible, onClose }: Props) {
  const colors = useColors();
  const styles = useMemo(() => createStyles(colors), [colors]);

  const [stage, setStage] = useState<Stage>('checking');
  const [release, setRelease] = useState<ReleaseInfo | null>(null);
  const [progress, setProgress] = useState<DownloadProgress>({ received: 0, total: 0, progress: 0 });
  const [downloadedPath, setDownloadedPath] = useState<string | null>(null);
  const [errorText, setErrorText] = useState('');
  const mountedRef = useRef(true);
  const nativeSupported = hasNativeUpdater();

  useEffect(() => {
    mountedRef.current = true;
    return () => { mountedRef.current = false; };
  }, []);

  const handleClose = useCallback(() => {
    setStage('checking');
    setErrorText('');
    setDownloadedPath(null);
    setProgress({ received: 0, total: 0, progress: 0 });
    onClose();
  }, [onClose]);

  const runCheck = useCallback(async () => {
    setStage('checking');
    setErrorText('');
    setDownloadedPath(null);
    setProgress({ received: 0, total: 0, progress: 0 });
    try {
      const info = await checkForUpdate(APP_VERSION);
      if (!mountedRef.current) return;
      setRelease(info);
      setStage(info.isUpdateAvailable ? 'available' : 'up_to_date');
    } catch (error) {
      if (!mountedRef.current) return;
      setErrorText(error instanceof Error ? error.message : 'Could not check for updates.');
      setStage('error');
    }
  }, []);

  useEffect(() => {
    if (!visible) return;
    let cancelled = false;
    void checkForUpdate(APP_VERSION).then(
      (info) => {
        if (cancelled || !mountedRef.current) return;
        setRelease(info);
        setErrorText('');
        setStage(info.isUpdateAvailable ? 'available' : 'up_to_date');
      },
      (error: unknown) => {
        if (cancelled || !mountedRef.current) return;
        setErrorText(error instanceof Error ? error.message : 'Could not check for updates.');
        setStage('error');
      },
    );
    return () => { cancelled = true; };
  }, [visible]);

  // When returning from Android's "Install unknown apps" settings screen, update readiness automatically.
  useEffect(() => {
    if (!visible || stage !== 'needs_permission' || !downloadedPath) return;
    const subscription = AppState.addEventListener('change', (nextState) => {
      if (nextState !== 'active') return;
      void canRequestPackageInstalls().then((allowed) => {
        if (allowed && mountedRef.current) {
          setStage('ready_to_install');
        }
      });
    });
    return () => subscription.remove();
  }, [visible, stage, downloadedPath]);

  const openBrowserFallback = async () => {
    const targetUrl = release?.releaseUrl || RELEASES_PAGE_URL;
    try {
      await Linking.openURL(targetUrl);
      handleClose();
    } catch {
      setErrorText('Could not open GitHub Releases in your browser.');
      setStage('error');
    }
  };

  const launchInstall = async (apkPath: string) => {
    setErrorText('');
    try {
      const result = await installDownloadedApk(apkPath);
      if (!mountedRef.current) return;
      if (result === 'needs_permission') {
        setStage('needs_permission');
        return;
      }
      setStage('ready_to_install');
    } catch (error) {
      if (!mountedRef.current) return;
      setErrorText(error instanceof Error ? error.message : 'Could not launch Android installer.');
      setStage('error');
    }
  };

  const startDownloadAndInstall = async () => {
    if (!release?.apkUrl) {
      await openBrowserFallback();
      return;
    }
    if (!nativeSupported) {
      await openBrowserFallback();
      return;
    }
    setErrorText('');
    setProgress({ received: 0, total: release.apkSize ?? 0, progress: 0 });
    setStage('downloading');
    try {
      const result = await downloadUpdateApk(
        release.apkUrl,
        release.expectedSha256,
        (nextProgress) => {
          if (mountedRef.current) setProgress(nextProgress);
        },
      );
      if (!mountedRef.current) return;
      setDownloadedPath(result.path);
      await launchInstall(result.path);
    } catch (error) {
      if (!mountedRef.current) return;
      setErrorText(error instanceof Error ? error.message : 'Download failed. Please try again.');
      setStage('error');
    }
  };

  const openAndroidInstallPermission = async () => {
    try {
      await openInstallPermissionSettings();
    } catch {
      setErrorText('Could not open Android install permission settings.');
      setStage('error');
    }
  };

  const pct = progress.progress >= 0 ? Math.round(progress.progress * 100) : null;
  const downloading = stage === 'downloading';

  return (
    <Modal
      visible={visible}
      transparent
      animationType="fade"
      onRequestClose={() => { if (!downloading) handleClose(); }}
    >
      <View style={styles.overlay}>
        <Pressable
          accessibilityRole="button"
          accessibilityLabel="Close update dialog"
          style={StyleSheet.absoluteFill}
          disabled={downloading}
          onPress={handleClose}
        />
        <View style={styles.card}>
          <View style={styles.header}>
            <View style={styles.headerText}>
              <Text style={styles.title}>App updates</Text>
              <Text style={styles.subtitle}>Installed: {APP_VERSION_LABEL}</Text>
            </View>
            <Pressable
              accessibilityRole="button"
              accessibilityLabel="Close"
              disabled={downloading}
              onPress={handleClose}
              hitSlop={8}
            >
              <MaterialCommunityIcons name="close" size={22} color={colors.muted} />
            </Pressable>
          </View>

          {stage === 'checking' && (
            <View style={styles.centerBlock}>
              <ActivityIndicator size="large" color={colors.ocean} />
              <Text style={styles.bodyText}>Checking GitHub Releases for updates…</Text>
            </View>
          )}

          {stage === 'up_to_date' && (
            <View style={styles.section}>
              <View style={styles.statusBannerOk}>
                <MaterialCommunityIcons name="check-circle-outline" size={22} color={colors.positive} />
                <View style={styles.flex}>
                  <Text style={styles.statusOkTitle}>You&apos;re up to date</Text>
                  <Text style={styles.statusSubtext}>
                    Latest published release: v{release?.version ?? APP_VERSION}
                  </Text>
                </View>
              </View>
              <PrimaryButton label="Check again" onPress={() => void runCheck()} />
              <Pressable onPress={() => void openBrowserFallback()} style={styles.linkButton}>
                <Text style={styles.linkText}>View all releases on GitHub</Text>
                <MaterialCommunityIcons name="open-in-new" size={15} color={colors.ocean} />
              </Pressable>
            </View>
          )}

          {stage === 'available' && release && (
            <View style={styles.section}>
              <View style={styles.versionBadgeRow}>
                <View style={styles.badge}>
                  <MaterialCommunityIcons name="cellphone-arrow-down" size={16} color={colors.ocean} />
                  <Text style={styles.badgeText}>v{APP_VERSION} → v{release.version}</Text>
                </View>
                {!!release.apkSize && (
                  <Text style={styles.metaText}>{formatBytes(release.apkSize)}</Text>
                )}
              </View>

              {!!release.notes && (
                <ScrollView style={styles.notesBox} nestedScrollEnabled>
                  <Text style={styles.notesText}>{release.notes}</Text>
                </ScrollView>
              )}

              {!release.apkUrl && (
                <Text style={styles.warningText}>
                  Release v{release.version} does not have an APK attached yet. You can open GitHub Releases to check.
                </Text>
              )}

              <PrimaryButton
                label={
                  nativeSupported && release.apkUrl
                    ? `Download & install v${release.version}`
                    : `Open v${release.version} on GitHub`
                }
                onPress={() => void startDownloadAndInstall()}
              />
              <Pressable onPress={handleClose} style={styles.cancelButton}>
                <Text style={styles.cancelText}>Later</Text>
              </Pressable>
            </View>
          )}

          {stage === 'downloading' && (
            <View style={styles.section}>
              <Text style={styles.bodyStrong}>
                Downloading AquaTrack v{release?.version}…
              </Text>
              <View style={styles.progressTrack}>
                <View style={[styles.progressFill, { width: `${pct ?? 20}%` }]} />
              </View>
              <View style={styles.progressMetaRow}>
                <Text style={styles.metaText}>
                  {formatBytes(progress.received)}
                  {progress.total > 0 ? ` / ${formatBytes(progress.total)}` : ''}
                </Text>
                <Text style={styles.metaStrong}>{pct !== null ? `${pct}%` : 'Downloading…'}</Text>
              </View>
              <Text style={styles.hintText}>
                Keep AquaTrack open until the Android installer appears.
              </Text>
            </View>
          )}

          {stage === 'needs_permission' && (
            <View style={styles.section}>
              <View style={styles.infoBox}>
                <MaterialCommunityIcons name="shield-check-outline" size={22} color={colors.ocean} />
                <View style={styles.flex}>
                  <Text style={styles.bodyStrong}>One-time Android permission needed</Text>
                  <Text style={styles.bodyText}>
                    Turn on &ldquo;Allow from this source&rdquo; for AquaTrack, then return here to finish installing v{release?.version}.
                  </Text>
                </View>
              </View>
              <PrimaryButton
                label="Open Android Settings"
                onPress={() => void openAndroidInstallPermission()}
              />
              {downloadedPath && (
                <Pressable onPress={() => void launchInstall(downloadedPath)} style={styles.linkButton}>
                  <Text style={styles.linkText}>I already enabled it — install now</Text>
                </Pressable>
              )}
            </View>
          )}

          {stage === 'ready_to_install' && downloadedPath && (
            <View style={styles.section}>
              <View style={styles.statusBannerOk}>
                <MaterialCommunityIcons name="package-down" size={22} color={colors.positive} />
                <View style={styles.flex}>
                  <Text style={styles.statusOkTitle}>Update ready (v{release?.version})</Text>
                  <Text style={styles.statusSubtext}>
                    Tap below if the Android Update popup didn&apos;t stay open.
                  </Text>
                </View>
              </View>
              <PrimaryButton
                label={`Install v${release?.version}`}
                onPress={() => void launchInstall(downloadedPath)}
              />
              <Pressable onPress={handleClose} style={styles.cancelButton}>
                <Text style={styles.cancelText}>Close</Text>
              </Pressable>
            </View>
          )}

          {stage === 'error' && (
            <View style={styles.section}>
              <View style={styles.errorBox}>
                <MaterialCommunityIcons name="alert-circle-outline" size={20} color={colors.critical} />
                <Text accessibilityRole="alert" style={styles.errorText}>{errorText}</Text>
              </View>
              <PrimaryButton label="Try again" onPress={() => void runCheck()} />
              <Pressable onPress={() => void openBrowserFallback()} style={styles.linkButton}>
                <Text style={styles.linkText}>Open GitHub Releases in browser</Text>
                <MaterialCommunityIcons name="open-in-new" size={15} color={colors.ocean} />
              </Pressable>
            </View>
          )}
        </View>
      </View>
    </Modal>
  );
}

function createStyles(colors: AppColors) {
  return StyleSheet.create({
    flex: { flex: 1 },
    overlay: {
      flex: 1,
      justifyContent: 'center',
      padding: 20,
      backgroundColor: 'rgba(7, 24, 31, 0.5)',
    },
    card: {
      width: '100%',
      maxWidth: 420,
      alignSelf: 'center',
      padding: 20,
      borderRadius: 16,
      borderWidth: 1,
      borderColor: colors.line,
      backgroundColor: colors.surface,
      gap: 16,
      elevation: 8,
      shadowColor: '#000000',
      shadowOffset: { width: 0, height: 6 },
      shadowOpacity: 0.22,
      shadowRadius: 14,
    },
    header: {
      flexDirection: 'row',
      alignItems: 'flex-start',
      justifyContent: 'space-between',
      gap: 12,
    },
    headerText: { flex: 1, gap: 2 },
    title: { color: colors.ink, fontSize: 19, fontWeight: '800' },
    subtitle: { color: colors.muted, fontSize: 12 },
    centerBlock: { alignItems: 'center', justifyContent: 'center', gap: 12, paddingVertical: 18 },
    section: { gap: 12 },
    bodyStrong: { color: colors.ink, fontSize: 14, fontWeight: '700' },
    bodyText: { color: colors.muted, fontSize: 13, lineHeight: 19 },
    statusBannerOk: {
      flexDirection: 'row',
      alignItems: 'center',
      gap: 10,
      padding: 12,
      borderRadius: 10,
      borderWidth: 1,
      borderColor: colors.positiveBorder,
      backgroundColor: colors.positiveLight,
    },
    statusOkTitle: { color: colors.positive, fontSize: 14, fontWeight: '800' },
    statusSubtext: { color: colors.ink, fontSize: 12, marginTop: 2 },
    versionBadgeRow: {
      flexDirection: 'row',
      alignItems: 'center',
      justifyContent: 'space-between',
      gap: 8,
    },
    badge: {
      flexDirection: 'row',
      alignItems: 'center',
      gap: 6,
      paddingHorizontal: 10,
      paddingVertical: 6,
      borderRadius: 99,
      backgroundColor: colors.aquaLight,
    },
    badgeText: { color: colors.ocean, fontSize: 13, fontWeight: '800' },
    metaText: { color: colors.muted, fontSize: 12 },
    metaStrong: { color: colors.ink, fontSize: 12, fontWeight: '800' },
    notesBox: {
      maxHeight: 160,
      padding: 12,
      borderRadius: 10,
      borderWidth: 1,
      borderColor: colors.line,
      backgroundColor: colors.surfaceAlt,
    },
    notesText: { color: colors.ink, fontSize: 12, lineHeight: 18 },
    warningText: { color: colors.warning, fontSize: 12, lineHeight: 17 },
    progressTrack: {
      height: 10,
      borderRadius: 99,
      overflow: 'hidden',
      backgroundColor: colors.neutralLight,
    },
    progressFill: {
      height: '100%',
      borderRadius: 99,
      backgroundColor: colors.ocean,
    },
    progressMetaRow: {
      flexDirection: 'row',
      alignItems: 'center',
      justifyContent: 'space-between',
    },
    hintText: { color: colors.muted, fontSize: 12 },
    infoBox: {
      flexDirection: 'row',
      alignItems: 'flex-start',
      gap: 10,
      padding: 12,
      borderRadius: 10,
      borderWidth: 1,
      borderColor: colors.line,
      backgroundColor: colors.surfaceAlt,
    },
    errorBox: {
      flexDirection: 'row',
      alignItems: 'center',
      gap: 8,
      padding: 12,
      borderRadius: 10,
      borderWidth: 1,
      borderColor: colors.criticalBorder,
      backgroundColor: colors.criticalLight,
    },
    errorText: { flex: 1, color: colors.critical, fontSize: 13, lineHeight: 18 },
    linkButton: {
      flexDirection: 'row',
      alignItems: 'center',
      justifyContent: 'center',
      gap: 6,
      paddingVertical: 8,
    },
    linkText: { color: colors.ocean, fontSize: 13, fontWeight: '700' },
    cancelButton: { minHeight: 38, alignItems: 'center', justifyContent: 'center' },
    cancelText: { color: colors.muted, fontSize: 13, fontWeight: '700' },
  });
}
