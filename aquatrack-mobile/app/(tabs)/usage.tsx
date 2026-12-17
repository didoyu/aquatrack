import { useQuery } from '@tanstack/react-query';
import { useIsFocused } from 'expo-router';
import { useState } from 'react';
import { Pressable, RefreshControl, ScrollView, Text, View } from 'react-native';
import { api } from '@/api/client';
import { Card, ErrorState, LoadingState, Page, PageHeading } from '@/components/ui';
import { useColors } from '@/constants/theme';
import { useHousehold } from '@/hooks/useHousehold';
import { MonthlyMetrics, Reading, UsageSummary, Paginated } from '@/models/types';
import { formatDate, formatMoney, formatNumber } from '@/utils/format';

const periods = ['daily', 'weekly', 'monthly'] as const;
type Period = typeof periods[number];
const monthlyMetricOptions = [
  { key: 'consumption', label: 'Consumption', title: 'Water Consumption', unit: 'L', digits: 0 },
  { key: 'billing', label: 'Actual Bill', title: 'Actual Monthly Bill', unit: '₱', digits: 2 },
  { key: 'pressure', label: 'Pressure', title: 'Average Pressure', unit: 'PSI', digits: 1 },
  { key: 'flow', label: 'Flow', title: 'Average Flow Rate', unit: 'L/min', digits: 2 },
] as const;
type MonthlyMetricKey = typeof monthlyMetricOptions[number]['key'];

function monthlyMetricValue(item: MonthlyMetrics, metric: MonthlyMetricKey) {
  switch (metric) {
    case 'consumption': return item.total_consumption_liters;
    case 'billing': return item.estimated_bill_php;
    case 'pressure': return item.average_pressure_psi;
    case 'flow': return item.average_flow_rate_lpm;
  }
}

function formatMonthlyValue(value: number | null, metric: MonthlyMetricKey, digits: number) {
  return metric === 'billing' ? formatMoney(value) : formatNumber(value, digits);
}

export default function UsageScreen() {
  const focused = useIsFocused();
  const colors = useColors();
  const [period, setPeriod] = useState<Period>('daily');
  const [monthlyMetric, setMonthlyMetric] = useState<MonthlyMetricKey>('consumption');
  const [selectedMonth, setSelectedMonth] = useState('');
  const [pageState, setPageState] = useState<{ householdId?: number; page: number }>({ page: 1 });
  const [isPullRefreshing, setIsPullRefreshing] = useState(false);
  const { household, isLoading: householdsLoading } = useHousehold();
  const readingPage = pageState.householdId === household?.id ? pageState.page : 1;
  const setReadingPage = (nextPage: number) => setPageState({ householdId: household?.id, page: Math.max(1, nextPage) });
  const monthlyMetrics = useQuery({
    queryKey: ['monthly-metrics', household?.id],
    enabled: focused && !!household,
    refetchInterval: 120_000,
    retry: false,
    queryFn: async () => (await api.get<MonthlyMetrics[]>(`/households/${household?.id}/monthly-metrics/`)).data,
  });
  const usage = useQuery({
    queryKey: ['usage', household?.id, period],
    enabled: focused && !!household,
    queryFn: async () => (await api.get<UsageSummary[]>(`/households/${household?.id}/usage/?period=${period}`)).data,
  });
  const READINGS_PAGE_SIZE = 12;
  const readings = useQuery({
    queryKey: ['readings', household?.id, readingPage],
    enabled: focused && !!household,
    queryFn: async () => (await api.get<Paginated<Reading>>(`/readings/?household=${household?.id}&page_size=${READINGS_PAGE_SIZE}&page=${readingPage}`)).data,
  });
  const refreshUsage = async () => {
    setIsPullRefreshing(true);
    try {
      await Promise.all([usage.refetch(), readings.refetch(), monthlyMetrics.refetch()]);
    } finally {
      setIsPullRefreshing(false);
    }
  };

  if (householdsLoading || usage.isLoading) return <LoadingState label="Loading water usage" />;
  if (usage.isError) return <ErrorState message="Could not load water usage." onRetry={() => void usage.refetch()} />;
  const max = Math.max(...(usage.data ?? []).map((item) => item.total_consumption), 1);
  const metricDetails = monthlyMetricOptions.find((item) => item.key === monthlyMetric)!;
  const monthlyData = monthlyMetrics.data ?? [];
  const selectedMonthlyData = monthlyData.find((item) => item.month === selectedMonth)
    ?? monthlyData[monthlyData.length - 1];
  const metricValues = monthlyData.map((item) => monthlyMetricValue(item, monthlyMetric));
  const monthlyMax = Math.max(...metricValues.filter((value): value is number => value !== null), 1);
  const selectedMonthLabel = selectedMonthlyData
    ? new Date(`${selectedMonthlyData.month}T12:00:00`).toLocaleDateString(undefined, { month: 'long', year: 'numeric' })
    : '';

  return <Page refreshControl={<RefreshControl refreshing={isPullRefreshing} onRefresh={() => void refreshUsage()} tintColor={colors.oceanDeep} />}>
    <PageHeading title="Usage History" subtitle={household?.name ?? 'Water consumption over time'} eyebrow="AQUATRACK · USAGE" />
    <Card>
      <Text style={{ color: colors.ink, fontWeight: '800', fontSize: 15 }}>Compare monthly metrics</Text>
      <Text style={{ color: colors.muted, fontSize: 12, lineHeight: 18, marginTop: 5 }}>Consumption and bills are monthly totals. Pressure and flow show monthly averages.</Text>
      <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={{ gap: 7, paddingVertical: 12 }}>
        {monthlyMetricOptions.map((option) => {
          const selected = monthlyMetric === option.key;
          return <Pressable
            key={option.key}
            accessibilityRole="button"
            accessibilityState={{ selected }}
            onPress={() => setMonthlyMetric(option.key)}
            style={{ paddingHorizontal: 12, paddingVertical: 8, borderRadius: 7, backgroundColor: selected ? colors.ocean : colors.surfaceAlt }}
          >
            <Text style={{ color: selected ? '#fff' : colors.muted, fontWeight: '700', fontSize: 12 }}>{option.label}</Text>
          </Pressable>;
        })}
      </ScrollView>
      <Text style={{ color: colors.ink, fontWeight: '800', fontSize: 14 }}>{metricDetails.title} · {metricDetails.unit}</Text>
      {monthlyMetrics.isError
        ? <Text style={{ color: colors.critical, fontSize: 12, marginTop: 12 }}>Could not load monthly metrics.</Text>
        : monthlyMetrics.isLoading
          ? <Text style={{ color: colors.muted, marginTop: 14 }}>Loading monthly metrics…</Text>
          : !monthlyData.length
            ? <Text style={{ color: colors.muted, marginTop: 14 }}>No monthly readings are available yet.</Text>
            : <ScrollView horizontal showsHorizontalScrollIndicator contentContainerStyle={{ minWidth: Math.max(monthlyData.length * 62, 280), flexDirection: 'row', alignItems: 'flex-end', gap: 8, paddingTop: 20, paddingBottom: 8 }}>
              {monthlyData.map((item) => {
                const value = monthlyMetricValue(item, monthlyMetric);
                const date = new Date(`${item.month}T12:00:00`);
                const label = date.toLocaleDateString(undefined, { month: 'short', year: '2-digit' });
                const selected = selectedMonthlyData?.month === item.month;
                const barHeight = value === null ? 0 : Math.max(4, value / monthlyMax * 120);
                return <Pressable
                  key={item.month}
                  accessibilityRole="button"
                  accessibilityLabel={`${label}: ${formatMonthlyValue(value, monthlyMetric, metricDetails.digits)}. Select month.`}
                  accessibilityState={{ selected }}
                  onPress={() => setSelectedMonth(item.month)}
                  style={{ width: 54, height: 190, alignItems: 'center', justifyContent: 'flex-end', gap: 7 }}
                >
                  <Text numberOfLines={1} style={{ color: colors.ink, fontSize: 9, fontWeight: '700' }}>{formatMonthlyValue(value, monthlyMetric, metricDetails.digits)}</Text>
                  <View style={{ width: 34, height: barHeight, borderRadius: 5, backgroundColor: selected ? colors.positive : colors.aqua }} />
                  <Text style={{ color: colors.muted, fontSize: 10 }}>{label}</Text>
                </Pressable>;
              })}
            </ScrollView>}
      {selectedMonthlyData && <View style={{ borderTopWidth: 1, borderTopColor: colors.line, paddingTop: 12, marginTop: 4 }}>
        <Text style={{ color: colors.ink, fontWeight: '800', fontSize: 13, marginBottom: 8 }}>{selectedMonthLabel} summary</Text>
        <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: 8 }}>
          {monthlyMetricOptions.map((option) => <View key={option.key} style={{ width: '48%', padding: 9, borderRadius: 7, backgroundColor: colors.surfaceAlt }}>
            <Text style={{ color: colors.muted, fontSize: 10, fontWeight: '700' }}>{option.label}</Text>
            <Text style={{ color: colors.ink, fontSize: 13, fontWeight: '800', marginTop: 3 }}>
              {formatMonthlyValue(monthlyMetricValue(selectedMonthlyData, option.key), option.key, option.digits)}{option.key === 'billing' ? '' : ` ${option.unit}`}
            </Text>
          </View>)}
        </View>
      </View>}
    </Card>
    <Card>
      <Text style={{ color: colors.ink, fontWeight: '800', fontSize: 15 }}>Water consumption summaries</Text>
    <View style={{ flexDirection: 'row', padding: 4, borderRadius: 9, backgroundColor: colors.surfaceAlt, gap: 4 }}>
      {periods.map((value) => <Pressable key={value} onPress={() => setPeriod(value)} style={{ flex: 1, alignItems: 'center', paddingVertical: 9, borderRadius: 7, backgroundColor: period === value ? colors.surface : 'transparent' }}><Text style={{ color: period === value ? colors.ocean : colors.muted, fontWeight: '700', textTransform: 'capitalize' }}>{value}</Text></Pressable>)}
    </View>
      <Text style={{ color: colors.ink, fontWeight: '800', fontSize: 15 }}>Liters used · {period}</Text>
      {!usage.data?.length ? <Text style={{ color: colors.muted, marginTop: 18 }}>No usage summaries for this period yet.</Text> : <View style={{ minHeight: 215, flexDirection: 'row', alignItems: 'flex-end', gap: 7, paddingTop: 20 }}>
        {usage.data.map((item) => {
          const height = Math.max(4, item.total_consumption / max * 132);
          const date = new Date(item.period_start);
          const label = period === 'monthly' ? date.toLocaleString(undefined, { month: 'short' }) : `${date.getMonth() + 1}/${date.getDate()}`;
          return <View key={item.id} style={{ flex: 1, height: 185, alignItems: 'center', justifyContent: 'flex-end', gap: 7 }}>
            <Text numberOfLines={1} style={{ color: colors.ink, fontSize: 10, fontWeight: '700' }}>{formatNumber(item.total_consumption, 0)}</Text>
            <View style={{ width: '75%', maxWidth: 34, height, borderRadius: 5, backgroundColor: colors.aqua }} />
            <Text style={{ color: colors.muted, fontSize: 10 }}>{label}</Text>
          </View>;
        })}
      </View>}
      <Text style={{ color: colors.muted, fontSize: 11, marginTop: 8 }}>Volume in liters</Text>
    </Card>
    <Card>
      <View style={{ flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', gap: 8, marginBottom: 5 }}>
        <Text style={{ color: colors.ink, fontWeight: '800', fontSize: 15 }}>Sensor readings</Text>
        {!!readings.data?.count && (
          <Text style={{ color: colors.muted, fontSize: 11, fontWeight: '700' }}>
            {formatNumber(readings.data.count, 0)} total
          </Text>
        )}
      </View>
      {readings.isError && <Text style={{ color: colors.critical, fontSize: 12 }}>Readings are temporarily unavailable.</Text>}
      {readings.isLoading
        ? <Text style={{ color: colors.muted, marginTop: 10 }}>Loading readings…</Text>
        : !readings.data?.results?.length
          ? <Text style={{ color: colors.muted, marginTop: 10 }}>No sensor readings yet.</Text>
          : readings.data.results.map((reading) => <View key={reading.id} style={{ paddingVertical: 11, borderTopWidth: 1, borderTopColor: colors.line }}>
            <View style={{ flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', gap: 10 }}><Text style={{ color: colors.ink, fontWeight: '700', fontSize: 13 }}>{formatDate(reading.timestamp)}</Text><Text style={{ color: reading.is_anomalous ? colors.critical : colors.positive, fontSize: 11, fontWeight: '800' }}>{reading.is_anomalous ? 'ABNORMAL' : 'NORMAL'}</Text></View>
            <Text style={{ color: colors.muted, fontSize: 12, marginTop: 5 }}>{formatNumber(reading.flow_rate, 2)} L/min  ·  {formatNumber(reading.pressure_level, 1)} PSI</Text>
          </View>)}
      {(readings.data?.count ?? 0) > READINGS_PAGE_SIZE && (
        <View style={{ flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', gap: 10, borderTopWidth: 1, borderTopColor: colors.line, paddingTop: 12, marginTop: 6 }}>
          <Pressable
            accessibilityRole="button"
            disabled={!readings.data?.previous || readings.isFetching}
            onPress={() => setReadingPage(readingPage - 1)}
            style={{ paddingHorizontal: 12, paddingVertical: 8, borderRadius: 8, borderWidth: 1, borderColor: colors.line, backgroundColor: colors.surfaceAlt, opacity: !readings.data?.previous || readings.isFetching ? 0.45 : 1 }}
          >
            <Text style={{ color: colors.ink, fontSize: 12, fontWeight: '700' }}>Previous</Text>
          </Pressable>
          <Text style={{ color: colors.muted, fontSize: 12, fontWeight: '700' }}>
            Page {readingPage} of {Math.max(1, Math.ceil((readings.data?.count ?? 0) / READINGS_PAGE_SIZE))}
          </Text>
          <Pressable
            accessibilityRole="button"
            disabled={!readings.data?.next || readings.isFetching}
            onPress={() => setReadingPage(readingPage + 1)}
            style={{ paddingHorizontal: 12, paddingVertical: 8, borderRadius: 8, borderWidth: 1, borderColor: colors.line, backgroundColor: colors.surfaceAlt, opacity: !readings.data?.next || readings.isFetching ? 0.45 : 1 }}
          >
            <Text style={{ color: colors.ink, fontSize: 12, fontWeight: '700' }}>Next</Text>
          </Pressable>
        </View>
      )}
    </Card>
  </Page>;
}