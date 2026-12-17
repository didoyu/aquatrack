import { useQuery } from '@tanstack/react-query';
import { useState } from 'react';
import { RefreshControl, Text, View } from 'react-native';
import { api } from '@/api/client';
import { AdminRateEditorCard } from '@/components/AdminRateEditorCard';
import { BillCalculatorCard } from '@/components/BillCalculatorCard';
import { Card, ErrorState, LoadingState, Page, PageHeading, StatCard } from '@/components/ui';
import { useColors } from '@/constants/theme';
import { useHousehold } from '@/hooks/useHousehold';
import { Forecast } from '@/models/types';
import { useSessionStore } from '@/store/session';
import { formatMoney, formatNumber } from '@/utils/format';

export default function BillingScreen() {
  const colors = useColors();
  const isAdmin = useSessionStore((state) => state.user?.is_superuser === true);
  const [isPullRefreshing, setIsPullRefreshing] = useState(false);
  const { household, isLoading: householdsLoading } = useHousehold();
  const forecast = useQuery({
    queryKey: ['forecast', household?.id],
    enabled: !!household,
    queryFn: async () => (await api.get<Forecast>(`/billing/forecast/?household=${household?.id}`)).data,
  });
  const refreshForecast = async () => {
    setIsPullRefreshing(true);
    try {
      await forecast.refetch();
    } finally {
      setIsPullRefreshing(false);
    }
  };

  if (householdsLoading || forecast.isLoading) return <LoadingState label="Calculating your bill estimate" />;
  if (forecast.isError || !forecast.data) return <ErrorState message="Could not load your bill forecast." onRetry={() => void forecast.refetch()} />;
  const data = forecast.data;

  return <Page refreshControl={<RefreshControl refreshing={isPullRefreshing} onRefresh={() => void refreshForecast()} tintColor={colors.oceanDeep} />}>
    <PageHeading title="Current Bill & Forecast" subtitle={data.schedule} eyebrow="AQUATRACK · BILLING" />
    <Card style={{ backgroundColor: colors.ocean, borderColor: colors.ocean }}>
      <Text style={{ color: '#d9f7fa', fontSize: 12, fontWeight: '700' }}>Current bill to date</Text>
      <Text style={{ color: '#fff', fontSize: 34, fontWeight: '900', marginTop: 8 }}>{formatMoney(data.current_bill)}</Text>
      <Text style={{ color: '#d9f7fa', fontSize: 12, marginTop: 6 }}>COWD tariff applied to {formatNumber(data.consumed_to_date, 3)} cu.m recorded this month</Text>
    </Card>
    <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: 10 }}>
      <StatCard label="Used so far" value={`${formatNumber(data.consumed_to_date, 2)} cu.m`} icon="water-check-outline" />
      <StatCard label="Projected use" value={`${formatNumber(data.predicted_consumption, 2)} cu.m`} icon="chart-line" />
      <StatCard label="Projected bill" value={formatMoney(data.predicted_bill)} icon="receipt-text-outline" />
    </View>
    <Card>
      <Text style={{ color: colors.ink, fontWeight: '800', fontSize: 16, marginBottom: 12 }}>Current bill to date breakdown</Text>
      {data.current_bill_breakdown.map((item, index) => <View key={`${item.label}-${index}`} style={{ flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center', gap: 12, paddingVertical: 11, borderTopWidth: 1, borderTopColor: colors.line }}>
        <View style={{ flex: 1 }}><Text style={{ color: colors.ink, fontWeight: '700', fontSize: 13 }}>{item.label}</Text><Text style={{ color: colors.muted, fontSize: 11, marginTop: 3 }}>{formatNumber(item.cubic_meters, 2)} cu.m{item.rate ? ` · ${formatMoney(item.rate)}/cu.m` : ''}</Text></View>
        <Text style={{ color: colors.ink, fontWeight: '800' }}>{formatMoney(item.amount)}</Text>
      </View>)}
    </Card>
    <Card>
      <Text style={{ color: colors.ink, fontWeight: '800', fontSize: 16, marginBottom: 12 }}>Projected bill breakdown</Text>
      {data.breakdown.map((item, index) => <View key={`${item.label}-${index}`} style={{ flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center', gap: 12, paddingVertical: 11, borderTopWidth: 1, borderTopColor: colors.line }}>
        <View style={{ flex: 1 }}><Text style={{ color: colors.ink, fontWeight: '700', fontSize: 13 }}>{item.label}</Text><Text style={{ color: colors.muted, fontSize: 11, marginTop: 3 }}>{formatNumber(item.cubic_meters, 2)} cu.m{item.rate ? ` · ${formatMoney(item.rate)}/cu.m` : ''}</Text></View>
        <Text style={{ color: colors.ink, fontWeight: '800' }}>{formatMoney(item.amount)}</Text>
      </View>)}
    </Card>
    <BillCalculatorCard
      deviceCubicMeters={data.consumed_to_date}
      deviceCurrentBill={data.current_bill}
    />
    {isAdmin && <AdminRateEditorCard />}
    {data.pressure_signal?.possible_leak && <Card style={{ backgroundColor: colors.warningLight, borderColor: colors.warningBorder }}>
      <Text style={{ color: colors.warning, fontWeight: '800' }}>Possible pressure-related leak risk</Text>
      <Text style={{ color: colors.ink, marginTop: 5, lineHeight: 20 }}>Pressure is {data.pressure_signal.drop_percent}% below its recent baseline. The projected bill uses measured water volume; a leak may increase future usage.</Text>
    </Card>}
    <Text style={{ color: colors.muted, fontSize: 11, lineHeight: 17 }}>The month-end estimate projects recent water-volume usage through the rest of this month. Pressure drops flag possible leak risk but do not directly change the COWD tariff. The final COWD bill may differ.</Text>
  </Page>;
}