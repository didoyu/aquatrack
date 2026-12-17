import { Redirect, useIsFocused } from 'expo-router';
import { useQuery } from '@tanstack/react-query';
import { useState } from 'react';
import { MaterialCommunityIcons } from '@expo/vector-icons';
import { RefreshControl, Text, View } from 'react-native';
import { api, errorMessage } from '@/api/client';
import { Card, LoadingState, Page, PageHeading, Pill } from '@/components/ui';
import { useColors } from '@/constants/theme';
import type { AppColors } from '@/constants/theme';
import { useSessionStore } from '@/store/session';
import { formatDate, formatNumber } from '@/utils/format';
import type { AdminDevice, Paginated, SystemLog } from '@/models/types';

function statusTone(status: string): 'neutral' | 'positive' | 'warning' | 'critical' {
  if (status === 'online' || status === 'activity_detected') return 'positive';
  if (status === 'unverified' || status === 'degraded' || status === 'maintenance') return 'warning';
  if (status === 'offline' || status === 'faulty') return 'critical';
  return 'neutral';
}

function logTone(level: string): 'neutral' | 'positive' | 'warning' | 'critical' {
  if (level === 'info') return 'positive';
  if (level === 'warning') return 'warning';
  if (level === 'error' || level === 'critical') return 'critical';
  return 'neutral';
}

function uptimeLabel(seconds: number | null) {
  if (seconds === null) return '--';
  const days = Math.floor(seconds / 86400);
  const hours = Math.floor((seconds % 86400) / 3600);
  const minutes = Math.floor((seconds % 3600) / 60);
  return `${days ? `${days}d ` : ''}${hours}h ${minutes}m`;
}

export default function AdminDevicesLogsScreen() {
  const focused = useIsFocused();
  const colors = useColors();
  const styles = createStyles(colors);
  const [isPullRefreshing, setIsPullRefreshing] = useState(false);
  const isAdmin = useSessionStore((state) => state.user?.is_superuser === true);
  const devices = useQuery({
    queryKey: ['admin-devices'],
    enabled: focused && isAdmin,
    refetchInterval: 5000,
    queryFn: async () => (await api.get<Paginated<AdminDevice>>('/devices/?page_size=50')).data,
  });
  const logs = useQuery({
    queryKey: ['admin-system-logs'],
    enabled: focused && isAdmin,
    refetchInterval: 5000,
    queryFn: async () => (await api.get<Paginated<SystemLog>>('/logs/?page_size=20')).data,
  });

  if (!isAdmin) return <Redirect href="/(tabs)" />;
  if (devices.isLoading && logs.isLoading) return <LoadingState label="Loading devices and system logs" />;

  const refresh = () => {
    setIsPullRefreshing(true);
    void Promise.all([devices.refetch(), logs.refetch()])
      .finally(() => setIsPullRefreshing(false));
  };

  return <Page refreshControl={<RefreshControl refreshing={isPullRefreshing} onRefresh={refresh} tintColor={colors.oceanDeep} />}>
    <PageHeading title="Devices & Logs" subtitle="ESP32 connectivity, sensor status, latest diagnostics, and system events." eyebrow="AQUATRACK · ADMIN · DEVICES" />
    <Card style={{ gap: 11 }}>
      <View style={styles.sectionHeading}>
        <Text style={styles.sectionTitle}>Devices</Text>
        <Text style={styles.muted}>Refreshes every 5 sec</Text>
      </View>
      {devices.isError && <Text style={styles.error}>Could not load devices: {errorMessage(devices.error)}</Text>}
      {devices.isLoading && <Text style={styles.muted}>Loading devices…</Text>}
      {devices.data && !devices.data.results.length && <Text style={styles.muted}>No devices registered.</Text>}
      {devices.data?.results.map((device) => {
        const telemetry = device.latest_telemetry;
        return <View key={device.id} style={styles.device}>
          <View style={styles.deviceHeading}>
            <View style={{ flex: 1 }}>
              <Text style={styles.deviceName}>{device.device_name}</Text>
              <Text style={styles.muted}>Household #{device.household}</Text>
            </View>
            <Pill label={device.status} tone={statusTone(device.status)} />
          </View>
          <View style={styles.pills}>
            {device.sensors.map((sensor) => <Pill
              key={sensor.id}
              label={`${sensor.sensor_type}: ${sensor.connection_status.replace(/_/g, ' ')}`}
              tone={statusTone(sensor.connection_status)}
            />)}
          </View>
          {telemetry
            ? <View style={styles.telemetry}>
              <Text style={styles.telemetryTitle}>Latest diagnostics</Text>
              <Text style={styles.muted}>Pressure {formatNumber(telemetry.pressure_level, 1)} PSI · Sensor output {formatNumber(telemetry.pressure_sensor_voltage_v, 3)} V · ADC {formatNumber(telemetry.pressure_pin_voltage_v, 3)} V</Text>
              <Text style={styles.muted}>Flow {formatNumber(telemetry.flow_rate, 2)} L/min · Pulses {telemetry.flow_pulse_count ?? '--'} / {telemetry.sampling_interval}s</Text>
              <Text style={styles.muted}>Wi-Fi {telemetry.wifi_rssi_dbm == null ? '--' : `${telemetry.wifi_rssi_dbm} dBm`} · Uptime {uptimeLabel(telemetry.uptime_seconds)}</Text>
              <Text style={styles.muted}>Sampled {formatDate(telemetry.timestamp)}</Text>
            </View>
            : <Text style={styles.muted}>No readings received yet.</Text>}
          <View style={styles.deviceFooter}>
            <Text style={styles.muted}>Last seen {formatDate(device.last_seen)}</Text>
            <Text style={styles.muted}>Firmware {device.firmware_version || '--'}</Text>
          </View>
        </View>;
      })}
      <View style={styles.note}>
        <MaterialCommunityIcons name="information-outline" size={18} color={colors.ocean} />
        <Text style={styles.noteText}>Sensor online means fresh telemetry is arriving, not that wiring is proven healthy. Flow pulses require water movement; plausible pressure voltage alone does not prove sensor health.</Text>
      </View>
    </Card>

    <Card style={{ gap: 11 }}>
      <View style={styles.sectionHeading}>
        <Text style={styles.sectionTitle}>System logs</Text>
        <Text style={styles.muted}>Latest 20 · refreshes every 5 sec</Text>
      </View>
      {logs.isError && <Text style={styles.error}>Could not load system logs: {errorMessage(logs.error)}</Text>}
      {logs.isLoading && <Text style={styles.muted}>Loading system logs…</Text>}
      {logs.data && !logs.data.results.length && <Text style={styles.muted}>No system events recorded.</Text>}
      {logs.data?.results.map((log) => <View key={log.id} style={styles.logRow}>
        <View style={styles.logTop}>
          <Pill label={log.level} tone={logTone(log.level)} />
          <Text style={styles.muted}>{formatDate(log.created_at)}</Text>
        </View>
        <Text style={styles.logMessage}>{log.message}</Text>
        <Text style={styles.muted}>{log.source}{log.device ? ` · Device #${log.device}` : ''}{log.household ? ` · Household #${log.household}` : ''}</Text>
      </View>)}
    </Card>
  </Page>;
}

function createStyles(colors: AppColors) {
  return {
  sectionHeading: { flexDirection: 'row' as const, alignItems: 'center' as const, justifyContent: 'space-between' as const, gap: 8 },
  sectionTitle: { color: colors.ink, fontSize: 15, fontWeight: '800' as const },
  muted: { color: colors.muted, fontSize: 11, lineHeight: 17 },
  error: { color: colors.critical, fontSize: 12, lineHeight: 18 },
  device: { gap: 9, paddingVertical: 11, borderTopWidth: 1, borderTopColor: colors.line },
  deviceHeading: { flexDirection: 'row' as const, alignItems: 'center' as const, justifyContent: 'space-between' as const, gap: 10 },
  deviceName: { color: colors.ink, fontSize: 14, fontWeight: '800' as const },
  pills: { flexDirection: 'row' as const, flexWrap: 'wrap' as const, gap: 6 },
  telemetry: { gap: 4, padding: 11, borderRadius: 8, backgroundColor: colors.surfaceAlt },
  telemetryTitle: { color: colors.ink, fontSize: 12, fontWeight: '800' as const, marginBottom: 2 },
  deviceFooter: { flexDirection: 'row' as const, justifyContent: 'space-between' as const, gap: 8 },
  note: { flexDirection: 'row' as const, alignItems: 'flex-start' as const, gap: 8, paddingTop: 6 },
  noteText: { flex: 1, color: colors.muted, fontSize: 11, lineHeight: 17 },
  logRow: { gap: 5, paddingVertical: 10, borderTopWidth: 1, borderTopColor: colors.line },
  logTop: { flexDirection: 'row' as const, alignItems: 'center' as const, justifyContent: 'space-between' as const, gap: 8 },
  logMessage: { color: colors.ink, fontSize: 13, lineHeight: 18 },
  };
}
