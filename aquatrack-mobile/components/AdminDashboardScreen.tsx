import { useEffect, useMemo, useState, type ReactNode } from 'react';
import { useQuery } from '@tanstack/react-query';
import * as SecureStore from 'expo-secure-store';
import { MaterialCommunityIcons } from '@expo/vector-icons';
import { Modal, Pressable, RefreshControl, ScrollView, StyleSheet, Text, View } from 'react-native';
import { api, errorMessage } from '@/api/client';
import { Card, Page, PageHeading, Pill, StatCard } from '@/components/ui';
import { useColors } from '@/constants/theme';
import type { AppColors } from '@/constants/theme';
import { useSessionStore } from '@/store/session';
import { formatDate, formatMoney, formatNumber } from '@/utils/format';
import type { AdminUser, DashboardData, Household, MonthlyMetrics, Paginated, Reading } from '@/models/types';

const PAGE_SIZE = 50;

type PickerOption = { id: number; label: string; subtitle?: string };
type PickerSheetProps = {
  visible: boolean;
  title: string;
  options: PickerOption[];
  selectedId: number | null;
  onSelect: (id: number) => void;
  onClose: () => void;
  footer?: ReactNode;
};

const selectedId = (value: string | null) => {
  const parsed = Number(value);
  return Number.isInteger(parsed) && parsed > 0 ? parsed : null;
};

const displayName = (user: AdminUser) => [user.first_name, user.last_name].filter(Boolean).join(' ') || `User #${user.id}`;

function storageKeys(adminId: number) {
  const prefix = `aquatrack.admin.${adminId}`;
  return {
    user: `${prefix}.selected-user`,
    household: `${prefix}.selected-household`,
    page: `${prefix}.user-page`,
  };
}

async function saveSelection(adminId: number, userId: number | null, householdId: number | null, page: number) {
  const keys = storageKeys(adminId);
  await Promise.all([
    userId ? SecureStore.setItemAsync(keys.user, String(userId)) : SecureStore.deleteItemAsync(keys.user),
    householdId ? SecureStore.setItemAsync(keys.household, String(householdId)) : SecureStore.deleteItemAsync(keys.household),
    SecureStore.setItemAsync(keys.page, String(page)),
  ]);
}

function PickerSheet({ visible, title, options, selectedId: currentId, onSelect, onClose, footer }: PickerSheetProps) {
  const colors = useColors();
  const styles = useMemo(() => createStyles(colors), [colors]);
  return <Modal visible={visible} transparent animationType="slide" onRequestClose={onClose}>
    <View style={styles.modalRoot}>
      <Pressable accessibilityRole="button" accessibilityLabel="Close selector" style={StyleSheet.absoluteFill} onPress={onClose} />
      <View style={styles.sheet}>
        <View style={styles.sheetHeading}>
          <Text style={styles.sheetTitle}>{title}</Text>
          <Pressable accessibilityRole="button" accessibilityLabel="Close" hitSlop={10} onPress={onClose}>
            <MaterialCommunityIcons name="close" size={23} color={colors.muted} />
          </Pressable>
        </View>
        <ScrollView style={{ maxHeight: 420 }} keyboardShouldPersistTaps="handled">
          {options.length
            ? options.map((option) => {
              const isSelected = option.id === currentId;
              return <Pressable
                key={option.id}
                accessibilityRole="button"
                accessibilityState={{ selected: isSelected }}
                onPress={() => onSelect(option.id)}
                style={[styles.option, isSelected && styles.optionSelected]}
              >
                <View style={{ flex: 1 }}>
                  <Text style={[styles.optionTitle, isSelected && { color: colors.oceanDeep }]}>{option.label}</Text>
                  {!!option.subtitle && <Text style={styles.optionSubtitle}>{option.subtitle}</Text>}
                </View>
                {isSelected && <MaterialCommunityIcons name="check" size={19} color={colors.ocean} />}
              </Pressable>;
            })
            : <Text style={styles.emptyOption}>No options available.</Text>}
        </ScrollView>
        {footer}
      </View>
    </View>
  </Modal>;
}

function SelectionField({ label, value, onPress }: { label: string; value: string; onPress: () => void }) {
  const colors = useColors();
  const styles = useMemo(() => createStyles(colors), [colors]);
  return <View style={{ gap: 6 }}>
    <Text style={styles.fieldLabel}>{label}</Text>
    <Pressable accessibilityRole="button" onPress={onPress} style={({ pressed }) => [styles.selectionField, pressed && { opacity: 0.8 }]}>
      <Text numberOfLines={1} style={styles.selectionText}>{value}</Text>
      <MaterialCommunityIcons name="chevron-down" size={22} color={colors.ocean} />
    </Pressable>
  </View>;
}

function sensorTone(status: string): 'neutral' | 'positive' | 'warning' | 'critical' {
  if (status === 'online' || status === 'activity_detected') return 'positive';
  if (status === 'unverified' || status === 'degraded') return 'warning';
  if (status === 'faulty' || status === 'offline') return 'critical';
  return 'neutral';
}

type MonthlyMetricKey = 'total_consumption_liters' | 'average_flow_rate_lpm' | 'average_pressure_psi' | 'estimated_bill_php';
function MonthlyMetricChart({
  title, unit, valueKey, metrics, digits, money = false,
}: {
  title: string; unit: string; valueKey: MonthlyMetricKey; metrics: MonthlyMetrics[]; digits: number; money?: boolean;
}) {
  const colors = useColors();
  const styles = useMemo(() => createStyles(colors), [colors]);
  const values = metrics.map((item) => item[valueKey]);
  const max = Math.max(1, ...values.filter((value): value is number => value !== null));
  const formatValue = (value: number | null) => money ? formatMoney(value) : formatNumber(value, digits);

  return <Card style={{ gap: 10 }}>
    <Text style={styles.sectionTitle}>{title} · {unit}</Text>
    {!metrics.length
      ? <Text style={styles.muted}>No monthly data is available yet.</Text>
      : <ScrollView horizontal showsHorizontalScrollIndicator contentContainerStyle={styles.chart}>
        {metrics.map((item) => {
          const value = item[valueKey];
          const height = value === null ? 0 : Math.max(4, value / max * 92);
          const month = new Date(`${item.month.slice(0, 10)}T12:00:00`).toLocaleDateString(undefined, { month: 'short', year: '2-digit' });
          return <View key={item.month} style={styles.chartColumn}>
            <Text numberOfLines={1} style={styles.chartValue}>{formatValue(value)}</Text>
            <View style={styles.chartBarTrack}><View style={[styles.chartBar, { height }]} /></View>
            <Text style={styles.chartMonth}>{month}</Text>
          </View>;
        })}
      </ScrollView>}
  </Card>;
}

export default function AdminDashboardScreen() {
  const colors = useColors();
  const styles = useMemo(() => createStyles(colors), [colors]);
  const adminId = useSessionStore((state) => state.user?.id ?? 0);
  const setHouseholdId = useSessionStore((state) => state.setHouseholdId);
  const [selectionReady, setSelectionReady] = useState(false);
  const [isPullRefreshing, setIsPullRefreshing] = useState(false);
  const [userPage, setUserPage] = useState(1);
  const [selectedUserId, setSelectedUserId] = useState<number | null>(null);
  const [selectedHouseholdId, setSelectedHouseholdId] = useState<number | null>(null);
  const [readingPage, setReadingPage] = useState(1);
  const [picker, setPicker] = useState<'users' | 'households' | null>(null);
  const [storageError, setStorageError] = useState('');
  const keys = storageKeys(adminId);

  useEffect(() => {
    let active = true;
    const restoreSelection = async () => {
      try {
        const [savedUserId, savedHouseholdId, savedPage] = await Promise.all([
          SecureStore.getItemAsync(keys.user),
          SecureStore.getItemAsync(keys.household),
          SecureStore.getItemAsync(keys.page),
        ]);
        if (!active) return;
        setSelectedUserId(selectedId(savedUserId));
        setSelectedHouseholdId(selectedId(savedHouseholdId));
        setUserPage(selectedId(savedPage) ?? 1);
      } catch {
        if (active) setStorageError('Could not restore the last selected household on this device.');
      } finally {
        if (active) setSelectionReady(true);
      }
    };
    void restoreSelection();
    return () => { active = false; };
  }, [adminId, keys.household, keys.page, keys.user]);

  const users = useQuery({
    queryKey: ['admin-users', userPage],
    enabled: selectionReady,
    queryFn: async () => (await api.get<Paginated<AdminUser>>(`/auth/users/?page_size=${PAGE_SIZE}&page=${userPage}`)).data,
  });
  const userList = users.data?.results ?? [];
  const selectedUser = userList.find((user) => user.id === selectedUserId) ?? userList[0] ?? null;
  const households = selectedUser?.households ?? [];
  const selectedHousehold = households.find((household) => household.id === selectedHouseholdId)
    ?? households[0]
    ?? null;

  useEffect(() => {
    setHouseholdId(selectedHousehold?.id ?? null);
  }, [selectedHousehold?.id, setHouseholdId]);

  useEffect(() => {
    if (!users.data || !userList.length) return;
    const user = userList.find((item) => item.id === selectedUserId) ?? userList[0];
    const household = user.households.find((item) => item.id === selectedHouseholdId) ?? user.households[0] ?? null;
    if (user.id !== selectedUserId) setSelectedUserId(user.id);
    if ((household?.id ?? null) !== selectedHouseholdId) setSelectedHouseholdId(household?.id ?? null);
  }, [users.data, userList, selectedUserId, selectedHouseholdId]);

  useEffect(() => {
    if (!selectionReady || !selectedUser) return;
    void saveSelection(adminId, selectedUser.id, selectedHousehold?.id ?? null, userPage)
      .then(() => setStorageError(''))
      .catch(() => setStorageError('Could not save your selected household on this device.'));
  }, [adminId, selectionReady, selectedUser?.id, selectedHousehold?.id, userPage]);

  const dashboard = useQuery({
    queryKey: ['admin-dashboard', selectedHousehold?.id],
    enabled: !!selectedHousehold,
    refetchInterval: 3000,
    queryFn: async () => (await api.get<DashboardData>(`/households/${selectedHousehold?.id}/dashboard/`)).data,
  });
  const monthlyMetrics = useQuery({
    queryKey: ['admin-monthly-metrics', selectedHousehold?.id],
    enabled: !!selectedHousehold,
    refetchInterval: 30_000,
    queryFn: async () => (await api.get<MonthlyMetrics[]>(`/households/${selectedHousehold?.id}/monthly-metrics/`)).data,
  });
  const readings = useQuery({
    queryKey: ['admin-readings', selectedHousehold?.id, readingPage],
    enabled: !!selectedHousehold,
    refetchInterval: readingPage === 1 ? 5000 : false,
    queryFn: async () => (await api.get<Paginated<Reading>>(`/readings/?household=${selectedHousehold?.id}&page_size=20&page=${readingPage}`)).data,
  });

  const refresh = async () => {
    setIsPullRefreshing(true);
    try {
      await Promise.all([
        users.refetch(),
        ...(selectedHousehold ? [dashboard.refetch(), monthlyMetrics.refetch(), readings.refetch()] : []),
      ]);
    } finally {
      setIsPullRefreshing(false);
    }
  };
  const chooseUser = (id: number) => {
    const user = userList.find((item) => item.id === id);
    setSelectedUserId(id);
    setSelectedHouseholdId(user?.households[0]?.id ?? null);
    setReadingPage(1);
    setPicker(null);
  };
  const chooseHousehold = (id: number) => {
    setSelectedHouseholdId(id);
    setReadingPage(1);
    setPicker(null);
  };
  const changeUserPage = (page: number) => {
    setSelectedUserId(null);
    setSelectedHouseholdId(null);
    setReadingPage(1);
    setUserPage(page);
  };
  const userOptions = userList.map((user) => ({ id: user.id, label: displayName(user) }));
  const householdOptions: PickerOption[] = households.map((household: Household) => ({
    id: household.id,
    label: household.name,
    subtitle: [household.zone, household.barangay, household.municipality, household.province].filter(Boolean).join(', ') || household.address || undefined,
  }));
  const householdAddress = selectedHousehold
    ? [selectedHousehold.zone, selectedHousehold.barangay, selectedHousehold.municipality, selectedHousehold.province].filter(Boolean).join(', ') || selectedHousehold.address
    : '';

  return <>
    <Page refreshControl={<RefreshControl refreshing={isPullRefreshing} onRefresh={() => void refresh()} tintColor={colors.oceanDeep} />}>
      <PageHeading
        title="Admin Dashboard"
        subtitle={selectedUser ? `Viewing ${displayName(selectedUser)}${selectedHousehold ? ` · ${selectedHousehold.name}` : ''}. Usage, leaks, alerts, and billing follow this selection.` : 'Select a household user to view their dashboard.'}
        eyebrow="AQUATRACK · ADMIN"
      />
      <Card style={{ gap: 12 }}>
        <Text style={styles.sectionTitle}>Household account</Text>
        {users.isLoading && <Text style={styles.muted}>Loading household users…</Text>}
        {users.isError && <Text style={styles.error}>Could not load users: {errorMessage(users.error)}</Text>}
        {users.data && !userList.length && <Text style={styles.muted}>No user accounts found.</Text>}
        {!!selectedUser && <>
          <SelectionField label="User" value={displayName(selectedUser)} onPress={() => setPicker('users')} />
          {households.length > 1 && <SelectionField label="Household" value={selectedHousehold?.name ?? 'Select a household'} onPress={() => setPicker('households')} />}
          {!!householdAddress && <Text style={styles.muted}>{householdAddress}</Text>}
          {!selectedHousehold && <Text style={styles.muted}>This user has no household linked yet.</Text>}
          {users.data && users.data.count > PAGE_SIZE && <View style={styles.pagination}>
            <Text style={styles.muted}>User page {userPage} of {Math.ceil(users.data.count / PAGE_SIZE)}</Text>
            <View style={styles.pageButtons}>
              <Pressable disabled={!users.data.previous} onPress={() => changeUserPage(Math.max(1, userPage - 1))}><Text style={[styles.pageButton, !users.data.previous && styles.disabled]}>Previous</Text></Pressable>
              <Pressable disabled={!users.data.next} onPress={() => changeUserPage(userPage + 1)}><Text style={[styles.pageButton, !users.data.next && styles.disabled]}>Next</Text></Pressable>
            </View>
          </View>}
        </>}
        {!!storageError && <Text style={styles.error}>{storageError}</Text>}
      </Card>

      {selectedHousehold && <>
        <View style={styles.sectionHeading}>
          <Text style={styles.sectionTitle}>Household dashboard</Text>
          <Text style={styles.muted}>Live refresh · 3 sec</Text>
        </View>
        {dashboard.isLoading && <Card><Text style={styles.muted}>Loading household dashboard…</Text></Card>}
        {dashboard.isError && <Card><Text style={styles.error}>Could not load the dashboard: {errorMessage(dashboard.error)}</Text></Card>}
        {dashboard.data && <DashboardOverview data={dashboard.data} />}

        <View style={styles.sectionHeading}>
          <Text style={styles.sectionTitle}>Monthly comparisons</Text>
          <Text style={styles.muted}>12-month view</Text>
        </View>
        {monthlyMetrics.isError && <Card><Text style={styles.error}>Could not load monthly metrics: {errorMessage(monthlyMetrics.error)}</Text></Card>}
        {monthlyMetrics.isLoading && <Card><Text style={styles.muted}>Loading monthly comparisons…</Text></Card>}
        {monthlyMetrics.data && <>
          <MonthlyMetricChart title="Total Water Consumption" unit="L" valueKey="total_consumption_liters" metrics={monthlyMetrics.data} digits={0} />
          <MonthlyMetricChart title="Average Flow Rate" unit="L/min" valueKey="average_flow_rate_lpm" metrics={monthlyMetrics.data} digits={2} />
          <MonthlyMetricChart title="Average Pipe Pressure" unit="PSI" valueKey="average_pressure_psi" metrics={monthlyMetrics.data} digits={1} />
          <MonthlyMetricChart title="Estimated Monthly Bill" unit="₱" valueKey="estimated_bill_php" metrics={monthlyMetrics.data} digits={2} money />
        </>}

        <Card style={{ gap: 9 }}>
          <View style={styles.sectionHeading}>
            <Text style={styles.sectionTitle}>Sensor readings</Text>
            <Text style={styles.muted}>{readings.data?.count ?? 0} total</Text>
          </View>
          {readings.isLoading && <Text style={styles.muted}>Loading sensor readings…</Text>}
          {readings.isError && <Text style={styles.error}>Could not load readings: {errorMessage(readings.error)}</Text>}
          {readings.data && !readings.data.results.length && <Text style={styles.muted}>No readings have been recorded for this household.</Text>}
          {readings.data?.results.map((reading) => <View key={reading.id} style={styles.readingRow}>
            <View style={{ flex: 1 }}>
              <Text style={styles.readingTitle}>Flow {formatNumber(reading.flow_rate, 2)} L/min · Pressure {formatNumber(reading.pressure_level, 1)} PSI</Text>
              <Text style={styles.muted}>{formatDate(reading.timestamp)} · Sensor #{reading.sensor}</Text>
              <Text style={styles.muted}>Meter {formatNumber(reading.water_volume, 2)} L · Interval {reading.sampling_interval}s</Text>
            </View>
            <Pill label={reading.is_anomalous ? 'Abnormal' : 'Normal'} tone={reading.is_anomalous ? 'critical' : 'positive'} />
          </View>)}
          {!!readings.data?.results.length && <View style={styles.pagination}>
            <Text style={styles.muted}>Page {readingPage}</Text>
            <View style={styles.pageButtons}>
              <Pressable disabled={!readings.data.previous} onPress={() => setReadingPage((page) => Math.max(1, page - 1))}><Text style={[styles.pageButton, !readings.data.previous && styles.disabled]}>Previous</Text></Pressable>
              <Pressable disabled={!readings.data.next} onPress={() => setReadingPage((page) => page + 1)}><Text style={[styles.pageButton, !readings.data.next && styles.disabled]}>Next</Text></Pressable>
            </View>
          </View>}
        </Card>
      </>}
    </Page>
    <PickerSheet
      visible={picker === 'users'}
      title="Select Household User"
      options={userOptions}
      selectedId={selectedUser?.id ?? null}
      onSelect={chooseUser}
      onClose={() => setPicker(null)}
      footer={users.data && users.data.count > PAGE_SIZE
        ? <View style={styles.sheetFooter}>
          <Pressable disabled={!users.data.previous} onPress={() => changeUserPage(Math.max(1, userPage - 1))}><Text style={[styles.pageButton, !users.data.previous && styles.disabled]}>Previous</Text></Pressable>
          <Text style={styles.muted}>{userPage} / {Math.ceil(users.data.count / PAGE_SIZE)}</Text>
          <Pressable disabled={!users.data.next} onPress={() => changeUserPage(userPage + 1)}><Text style={[styles.pageButton, !users.data.next && styles.disabled]}>Next</Text></Pressable>
        </View>
        : undefined}
    />
    <PickerSheet
      visible={picker === 'households'}
      title="Select Household"
      options={householdOptions}
      selectedId={selectedHousehold?.id ?? null}
      onSelect={chooseHousehold}
      onClose={() => setPicker(null)}
    />
  </>;
}

function DashboardOverview({ data }: { data: DashboardData }) {
  const colors = useColors();
  const styles = useMemo(() => createStyles(colors), [colors]);
  const leak = data.active_leak;
  const billUsage = `Usage: ${formatNumber(data.month_to_date_consumption_cubic_meters, 2)} / ${formatNumber(data.minimum_charge_volume_cubic_meters, 0)} m³${data.month_to_date_consumption_cubic_meters <= data.minimum_charge_volume_cubic_meters ? ' · minimum charge applies' : ''}`;
  const projectedUsage = `Projected use: ${formatNumber(data.projected_consumption_cubic_meters, 2)} / ${formatNumber(data.minimum_charge_volume_cubic_meters, 0)} m³${data.projected_consumption_cubic_meters <= data.minimum_charge_volume_cubic_meters ? ' · minimum charge applies' : ''}`;
  return <>
    <Card style={{ gap: 5 }}>
      <Text style={styles.sectionTitle}>{data.household.name}</Text>
      <Text style={styles.muted}>Last reading {formatDate(data.last_reading_at)}</Text>
      <View style={[styles.statusBanner, { backgroundColor: leak ? (leak.stage >= 2 ? colors.criticalLight : colors.warningLight) : colors.positiveLight }]}>
        <MaterialCommunityIcons name={leak ? 'water-alert-outline' : 'check-circle-outline'} size={21} color={leak ? (leak.stage >= 2 ? colors.critical : colors.warning) : colors.positive} />
        <View style={{ flex: 1 }}>
          <Text style={styles.readingTitle}>{leak ? (leak.stage >= 2 ? 'Critical leak warning' : 'Possible leak detected') : 'No leaks detected'}</Text>
          <Text style={styles.muted}>{leak ? `Abnormal flow for ${formatNumber(leak.duration_hours, 0)} hours.` : 'Water use looks normal.'}</Text>
        </View>
      </View>
    </Card>
    <View style={styles.statsGrid}>
      <StatCard label="Flow rate now" value={`${formatNumber(data.current_flow_rate, 2)} L/min`} icon="water" highlight />
      <StatCard label="Pipe pressure" value={`${formatNumber(data.current_pressure, 1)} PSI`} icon="gauge" />
      <StatCard label="Used today" value={`${formatNumber(data.today_consumption_liters, 0)} L`} icon="cup-water" />
      <StatCard label="Highest day this month" value={`${formatNumber(data.max_daily_consumption_liters, 0)} L`} icon="chart-bar" />
      <StatCard label="Average per hour today" value={`${formatNumber(data.average_hourly_usage_liters, 1)} L`} icon="clock-outline" />
      <StatCard label="Current bill to date" value={formatMoney(data.current_bill)} icon="receipt-text-outline" caption={billUsage} />
      <StatCard label="Projected bill" value={formatMoney(data.projected_bill)} icon="chart-line" caption={projectedUsage} />
    </View>
    <Card style={{ gap: 9 }}>
      <Text style={styles.sectionTitle}>Sensor units</Text>
      {data.devices.length
        ? data.devices.map((device) => <View key={device.id} style={styles.deviceRow}>
          <View style={{ flex: 1 }}>
            <Text style={styles.readingTitle}>{device.name}</Text>
            <Text style={styles.muted}>Last seen {formatDate(device.last_seen)}</Text>
            <View style={styles.pills}>
              {device.sensors.map((sensor) => <Pill key={sensor.id} label={`${sensor.sensor_type}: ${sensor.connection_status.replace(/_/g, ' ')}`} tone={sensorTone(sensor.connection_status)} />)}
            </View>
          </View>
          <Pill label={device.status} tone={device.status === 'online' ? 'positive' : 'critical'} />
        </View>)
        : <Text style={styles.muted}>No sensor unit is registered yet.</Text>}
      <Text style={styles.muted}>Sensor online means fresh telemetry is arriving, not that wiring is proven healthy. Flow pulses require water movement; plausible pressure voltage alone does not prove sensor health.</Text>
    </Card>
  </>;
}

function createStyles(colors: AppColors) {
  return StyleSheet.create({
  sectionTitle: { color: colors.ink, fontSize: 15, fontWeight: '800' },
  muted: { color: colors.muted, fontSize: 12, lineHeight: 18 },
  error: { color: colors.critical, fontSize: 12, lineHeight: 18 },
  fieldLabel: { color: colors.muted, fontSize: 11, fontWeight: '700' },
  selectionField: { minHeight: 46, flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', gap: 10, paddingHorizontal: 13, borderRadius: 9, borderWidth: 1, borderColor: colors.line, backgroundColor: colors.input },
  selectionText: { flex: 1, color: colors.ink, fontSize: 14, fontWeight: '700' },
  sectionHeading: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', gap: 8, marginTop: 2 },
  statsGrid: { flexDirection: 'row', flexWrap: 'wrap', gap: 9 },
  statusBanner: { flexDirection: 'row', alignItems: 'center', gap: 10, padding: 11, marginTop: 8, borderRadius: 8 },
  deviceRow: { flexDirection: 'row', alignItems: 'flex-start', justifyContent: 'space-between', gap: 10, paddingVertical: 10, borderTopWidth: 1, borderTopColor: colors.line },
  pills: { flexDirection: 'row', flexWrap: 'wrap', gap: 6, marginTop: 8 },
  readingRow: { flexDirection: 'row', alignItems: 'center', gap: 8, paddingVertical: 10, borderTopWidth: 1, borderTopColor: colors.line },
  readingTitle: { color: colors.ink, fontSize: 13, fontWeight: '700' },
  pagination: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center', paddingTop: 10 },
  pageButtons: { flexDirection: 'row', gap: 16 },
  pageButton: { color: colors.ocean, fontSize: 12, fontWeight: '800', paddingVertical: 6, paddingHorizontal: 4 },
  disabled: { color: colors.line },
  chart: { flexDirection: 'row', alignItems: 'flex-end', gap: 8, minHeight: 135, paddingTop: 8 },
  chartColumn: { width: 52, alignItems: 'center', justifyContent: 'flex-end', gap: 5 },
  chartValue: { maxWidth: 52, color: colors.ink, fontSize: 9, fontWeight: '700' },
  chartBarTrack: { width: 34, height: 96, justifyContent: 'flex-end', alignItems: 'center' },
  chartBar: { width: 28, borderRadius: 5, backgroundColor: colors.aqua },
  chartMonth: { color: colors.muted, fontSize: 9 },
  modalRoot: { flex: 1, justifyContent: 'flex-end', backgroundColor: 'rgba(11, 37, 49, .42)' },
  sheet: { maxHeight: '80%', paddingTop: 18, paddingHorizontal: 18, paddingBottom: 26, borderTopLeftRadius: 20, borderTopRightRadius: 20, backgroundColor: colors.surface },
  sheetHeading: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', paddingBottom: 12 },
  sheetTitle: { color: colors.ink, fontSize: 17, fontWeight: '800' },
  option: { minHeight: 52, flexDirection: 'row', alignItems: 'center', gap: 10, paddingVertical: 10, paddingHorizontal: 11, borderTopWidth: 1, borderTopColor: colors.line },
  optionSelected: { backgroundColor: colors.aquaLight },
  optionTitle: { color: colors.ink, fontSize: 14, fontWeight: '700' },
  optionSubtitle: { color: colors.muted, fontSize: 11, marginTop: 3 },
  emptyOption: { color: colors.muted, paddingVertical: 18, textAlign: 'center' },
  sheetFooter: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', paddingTop: 10, borderTopWidth: 1, borderTopColor: colors.line },
  });
}
