import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useState } from 'react';
import { Alert as NativeAlert, Linking, Pressable, RefreshControl, Switch, Text, View } from 'react-native';
import { MaterialCommunityIcons } from '@expo/vector-icons';
import { api, errorMessage } from '@/api/client';
import { Card, ErrorState, LoadingState, Page, PageHeading, Pill } from '@/components/ui';
import { useColors } from '@/constants/theme';
import { useHousehold } from '@/hooks/useHousehold';
import { Alert, Paginated } from '@/models/types';
import { useSessionStore } from '@/store/session';
import {
  AndroidPushSetupError,
  PushPermissionDeniedError,
  registerPushToken,
} from '@/utils/pushNotifications';
import { formatDate } from '@/utils/format';

export default function AlertsScreen() {
  const colors = useColors();
  const queryClient = useQueryClient();
  const isAdmin = useSessionStore((state) => state.user?.is_superuser === true);
  const [adminScope, setAdminScope] = useState<'all' | 'selected'>('all');
  const [pushStatus, setPushStatus] = useState('');
  const [isPullRefreshing, setIsPullRefreshing] = useState(false);
  const { household, isLoading: householdsLoading } = useHousehold();
  const filterByHousehold = !isAdmin || adminScope === 'selected';
  const profile = useQuery({
    queryKey: ['profile'],
    queryFn: async () => (await api.get<{ away_mode: boolean }>('/auth/me/')).data,
  });
  const updateAwayMode = useMutation({
    mutationFn: async (awayMode: boolean) =>
      (await api.patch<{ away_mode: boolean }>('/auth/me/', { away_mode: awayMode })).data,
    onSuccess: (data) => queryClient.setQueryData(['profile'], data),
    onError: (error) => NativeAlert.alert('Could not update Away Mode', errorMessage(error)),
  });
  const alerts = useQuery({
    queryKey: ['alerts', filterByHousehold ? household?.id : 'all'],
    enabled: !filterByHousehold || !!household,
    queryFn: async () => {
      const url = filterByHousehold && household ? `/alerts/?household=${household.id}` : '/alerts/';
      return (await api.get<Paginated<Alert>>(url)).data.results;
    },
  });
  const refreshAlerts = async () => {
    setIsPullRefreshing(true);
    try {
      await alerts.refetch();
    } finally {
      setIsPullRefreshing(false);
    }
  };
  const markRead = useMutation({
    mutationFn: async (id: number) => api.post(`/alerts/${id}/read/`),
    onSuccess: async () => queryClient.invalidateQueries({ queryKey: ['alerts'] }),
    onError: (error) => NativeAlert.alert('Could not update alert', errorMessage(error)),
  });
  const enablePush = async () => {
    setPushStatus('Registering this phone...');
    try {
      await registerPushToken();
      setPushStatus('This phone is registered for push alerts.');
    } catch (error) {
      const message = error instanceof Error ? error.message : 'Could not enable push notifications.';
      setPushStatus(message);
      if (error instanceof AndroidPushSetupError) {
        NativeAlert.alert('Android push setup required', message);
        return;
      }
      if (error instanceof PushPermissionDeniedError) {
        NativeAlert.alert('Notifications are off', message, [
          { text: 'Not now', style: 'cancel' },
          {
            text: 'Open Settings',
            onPress: () => {
              void Linking.openSettings().catch((settingsError: unknown) => {
                NativeAlert.alert('Could not open settings', errorMessage(settingsError));
              });
            },
          },
        ]);
        return;
      }
      NativeAlert.alert('Could not enable push notifications', message);
    }
  };

  if (householdsLoading || alerts.isLoading) return <LoadingState label="Loading alerts" />;
  if (alerts.isError) return <ErrorState message="Could not load alerts." onRetry={() => void alerts.refetch()} />;
  const unread = alerts.data?.filter((alert) => !alert.is_read).length ?? 0;

  return <Page refreshControl={<RefreshControl refreshing={isPullRefreshing} onRefresh={() => void refreshAlerts()} tintColor={colors.oceanDeep} />}>
    <PageHeading title="Alerts" subtitle={isAdmin && adminScope === 'all' ? 'All monitored households' : (household?.name ?? 'Leak warnings and sensor notices')} eyebrow="AQUATRACK · ALERTS" action={unread > 0 ? <Pill label={`${unread} new`} tone="warning" /> : undefined} />
    {isAdmin && (
      <View style={{ flexDirection: 'row', padding: 4, borderRadius: 10, backgroundColor: colors.surfaceAlt, borderWidth: 1, borderColor: colors.line, gap: 4 }}>
        <Pressable onPress={() => setAdminScope('all')} style={{ flex: 1, alignItems: 'center', paddingVertical: 8, borderRadius: 8, backgroundColor: adminScope === 'all' ? colors.surface : 'transparent' }}>
          <Text style={{ color: adminScope === 'all' ? colors.ocean : colors.muted, fontSize: 12, fontWeight: '800' }}>All households</Text>
        </Pressable>
        <Pressable disabled={!household} onPress={() => setAdminScope('selected')} style={{ flex: 1, alignItems: 'center', paddingVertical: 8, borderRadius: 8, backgroundColor: adminScope === 'selected' ? colors.surface : 'transparent', opacity: household ? 1 : 0.5 }}>
          <Text numberOfLines={1} style={{ color: adminScope === 'selected' ? colors.ocean : colors.muted, fontSize: 12, fontWeight: '800' }}>{household?.name ?? 'Selected house'}</Text>
        </Pressable>
      </View>
    )}
    <Card>
      <View style={{ flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center', gap: 12 }}>
        <View style={{ flex: 1 }}>
          <Text style={{ color: colors.ink, fontSize: 15, fontWeight: '800' }}>Away Mode</Text>
          <Text style={{ color: colors.muted, fontSize: 12, lineHeight: 18, marginTop: 4 }}>
            Push alerts stay on. When enabled, new alerts are also emailed to your account email.
          </Text>
        </View>
        <Switch
          accessibilityLabel="Away Mode"
          value={profile.data?.away_mode ?? false}
          disabled={!profile.data || updateAwayMode.isPending}
          onValueChange={(value) => updateAwayMode.mutate(value)}
          trackColor={{ true: colors.ocean }}
        />
      </View>
      <Pressable accessibilityRole="button" disabled={pushStatus === 'Registering this phone...'} onPress={() => void enablePush()} style={{ alignSelf: 'flex-start', marginTop: 14, paddingVertical: 5 }}>
        <Text style={{ color: colors.ocean, fontWeight: '800' }}>Enable push notifications on this phone</Text>
      </Pressable>
      {!!pushStatus && <Text accessibilityRole="alert" style={{ color: colors.muted, fontSize: 12, marginTop: 4 }}>{pushStatus}</Text>}
    </Card>
    {!alerts.data?.length && <Card><Text style={{ color: colors.muted }}>No alerts yet. New leak warnings will appear here.</Text></Card>}
    {alerts.data?.map((alert) => <Card key={alert.id} style={!alert.is_read ? { borderLeftWidth: 3, borderLeftColor: colors.aqua } : undefined}>
      {isAdmin && (alert.household_name || alert.household) && (
        <View style={{ flexDirection: 'row', alignItems: 'center', gap: 6, marginBottom: 8, paddingHorizontal: 9, paddingVertical: 5, borderRadius: 7, backgroundColor: colors.aquaLight, alignSelf: 'flex-start' }}>
          <MaterialCommunityIcons name="home-outline" size={14} color={colors.ocean} />
          <Text style={{ color: colors.ocean, fontSize: 12, fontWeight: '800' }}>
            {alert.household_name ?? `Household #${alert.household}`}
            {alert.household_owner ? ` · ${alert.household_owner}` : ''}
          </Text>
        </View>
      )}
      <View style={{ flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center', gap: 8 }}><Text style={{ color: colors.ink, flex: 1, fontSize: 15, fontWeight: '800', textTransform: 'capitalize' }}>{alert.alert_type.replaceAll('_', ' ')}</Text><Pill label={alert.severity} tone={alert.severity === 'critical' ? 'critical' : alert.severity === 'warning' ? 'warning' : 'neutral'} /></View>
      <Text style={{ color: colors.muted, fontSize: 11, marginTop: 6 }}>{formatDate(alert.sent_at)}</Text>
      <Text style={{ color: colors.ink, fontSize: 13, lineHeight: 20, marginTop: 10 }}>{alert.message}</Text>
      {!alert.is_read && <Pressable accessibilityRole="button" disabled={markRead.isPending} onPress={() => markRead.mutate(alert.id)} style={{ alignSelf: 'flex-start', marginTop: 12, paddingVertical: 5 }}><Text style={{ color: colors.ocean, fontWeight: '800' }}>Mark as read</Text></Pressable>}
    </Card>)}
  </Page>;
}