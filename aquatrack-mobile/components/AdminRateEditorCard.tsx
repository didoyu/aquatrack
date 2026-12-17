import { useMemo, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { MaterialCommunityIcons } from '@expo/vector-icons';
import { Alert as NativeAlert, Keyboard, Pressable, StyleSheet, Text, TextInput, View } from 'react-native';
import { api, errorMessage } from '@/api/client';
import { Card, PrimaryButton } from '@/components/ui';
import { useColors } from '@/constants/theme';
import type { AppColors } from '@/constants/theme';
import type { RateSchedule } from '@/models/types';

type EditableTier = {
  lower_bound: string;
  upper_bound: string;
  rate_per_cubic_meter: string;
};

type FormDraft = {
  scheduleId: number;
  name: string;
  minimumVolume: string;
  minimumCharge: string;
  tiers: EditableTier[];
};

function draftFromSchedule(schedule: RateSchedule): FormDraft {
  return {
    scheduleId: schedule.id,
    name: schedule.name,
    minimumVolume: String(schedule.minimum_volume),
    minimumCharge: String(schedule.minimum_charge),
    tiers: schedule.tiers.map((tier) => ({
      lower_bound: String(tier.lower_bound),
      upper_bound: tier.upper_bound == null ? '' : String(tier.upper_bound),
      rate_per_cubic_meter: String(tier.rate_per_cubic_meter),
    })),
  };
}

export function AdminRateEditorCard() {
  const colors = useColors();
  const styles = useMemo(() => createStyles(colors), [colors]);
  const queryClient = useQueryClient();
  const [expanded, setExpanded] = useState(false);
  const [draft, setDraft] = useState<FormDraft | null>(null);
  const [error, setError] = useState('');

  const rates = useQuery({
    queryKey: ['billing-rates'],
    queryFn: async () => (await api.get<RateSchedule>('/billing/rates/')).data,
  });

  const activeDraft = draft && rates.data && draft.scheduleId === rates.data.id
    ? draft
    : rates.data
      ? draftFromSchedule(rates.data)
      : null;

  const updateDraft = (updater: (current: FormDraft) => FormDraft) => {
    if (!activeDraft) return;
    setError('');
    setDraft(updater(activeDraft));
  };

  const saveMutation = useMutation({
    mutationFn: async (current: FormDraft) => {
      const payload = {
        name: current.name.trim(),
        minimum_volume: Number(current.minimumVolume),
        minimum_charge: Number(current.minimumCharge),
        tiers: current.tiers.map((tier) => ({
          lower_bound: Number(tier.lower_bound),
          upper_bound: tier.upper_bound.trim() ? Number(tier.upper_bound) : null,
          rate_per_cubic_meter: Number(tier.rate_per_cubic_meter),
        })),
      };
      return (await api.put<RateSchedule>('/billing/rates/', payload)).data;
    },
    onSuccess: async (updated) => {
      setDraft(draftFromSchedule(updated));
      setError('');
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ['billing-rates'] }),
        queryClient.invalidateQueries({ queryKey: ['forecast'] }),
        queryClient.invalidateQueries({ queryKey: ['dashboard'] }),
        queryClient.invalidateQueries({ queryKey: ['monthly-metrics'] }),
      ]);
      NativeAlert.alert('COWD rates updated', `All household bills now use ${updated.name} (min ₱${updated.minimum_charge}).`);
    },
    onError: (requestError) => {
      setError(errorMessage(requestError));
    },
  });

  const submit = () => {
    if (!activeDraft) return;
    Keyboard.dismiss();
    setError('');
    if (!activeDraft.name.trim()) {
      setError('Enter a tariff schedule name.');
      return;
    }
    const minVol = Number(activeDraft.minimumVolume);
    const minChg = Number(activeDraft.minimumCharge);
    if (!Number.isFinite(minVol) || minVol < 0 || !Number.isFinite(minChg) || minChg < 0) {
      setError('Minimum volume and minimum charge must be valid non-negative numbers.');
      return;
    }
    for (const tier of activeDraft.tiers) {
      const rate = Number(tier.rate_per_cubic_meter);
      if (!Number.isFinite(rate) || rate < 0) {
        setError('Every tier rate must be a valid non-negative number.');
        return;
      }
    }
    saveMutation.mutate(activeDraft);
  };

  return (
    <Card style={styles.card}>
      <Pressable
        accessibilityRole="button"
        onPress={() => setExpanded((value) => !value)}
        style={styles.headerRow}
      >
        <View style={{ flex: 1, gap: 3 }}>
          <Text style={styles.eyebrow}>ADMIN · TARIFF MANAGEMENT</Text>
          <Text style={styles.title}>Update COWD Rates</Text>
          <Text style={styles.subtitle}>
            Adjust minimum charge or tier prices whenever COWD updates its rates.
          </Text>
        </View>
        <MaterialCommunityIcons
          name={expanded ? 'chevron-up' : 'chevron-down'}
          size={22}
          color={colors.ocean}
        />
      </Pressable>

      {expanded && (
        rates.isLoading ? (
          <Text style={styles.subtitle}>Loading active COWD schedule…</Text>
        ) : !activeDraft ? (
          <Text style={styles.errorText}>Could not load COWD tariff schedule.</Text>
        ) : (
          <View style={styles.form}>
            <View style={styles.fieldGroup}>
              <Text style={styles.label}>Tariff schedule name</Text>
              <TextInput
                style={styles.input}
                value={activeDraft.name}
                onChangeText={(name) => updateDraft((cur) => ({ ...cur, name }))}
                placeholder="COWD 2026 Residential (1/2 inch)"
                placeholderTextColor={colors.muted}
              />
            </View>

            <View style={styles.row}>
              <View style={styles.col}>
                <Text style={styles.label}>Minimum volume (cu.m)</Text>
                <TextInput
                  style={styles.input}
                  value={activeDraft.minimumVolume}
                  onChangeText={(minimumVolume) => updateDraft((cur) => ({ ...cur, minimumVolume }))}
                  keyboardType="decimal-pad"
                />
              </View>
              <View style={styles.col}>
                <Text style={styles.label}>Minimum charge (₱)</Text>
                <TextInput
                  style={styles.input}
                  value={activeDraft.minimumCharge}
                  onChangeText={(minimumCharge) => updateDraft((cur) => ({ ...cur, minimumCharge }))}
                  keyboardType="decimal-pad"
                />
              </View>
            </View>

            <Text style={styles.sectionLabel}>COMMODITY TIER RATES (₱ / cu.m)</Text>
            {activeDraft.tiers.map((tier, index) => {
              const rangeLabel = tier.upper_bound
                ? `${Number(tier.lower_bound) + 1}–${Number(tier.upper_bound)} cu.m`
                : `${Number(tier.lower_bound)}+ cu.m`;
              return (
                <View key={`${tier.lower_bound}-${index}`} style={styles.tierRow}>
                  <Text style={styles.tierLabel}>{rangeLabel}</Text>
                  <TextInput
                    style={styles.tierInput}
                    value={tier.rate_per_cubic_meter}
                    onChangeText={(rate) =>
                      updateDraft((cur) => ({
                        ...cur,
                        tiers: cur.tiers.map((item, idx) =>
                          idx === index ? { ...item, rate_per_cubic_meter: rate } : item,
                        ),
                      }))
                    }
                    keyboardType="decimal-pad"
                    placeholder="0.00"
                    placeholderTextColor={colors.muted}
                  />
                </View>
              );
            })}

            {!!error && <Text accessibilityRole="alert" style={styles.errorText}>{error}</Text>}

            <PrimaryButton
              label={saveMutation.isPending ? 'Saving rates…' : 'Save COWD rates'}
              onPress={submit}
              disabled={saveMutation.isPending}
            />
          </View>
        )
      )}
    </Card>
  );
}

function createStyles(colors: AppColors) {
  return StyleSheet.create({
    card: { gap: 12 },
    headerRow: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', gap: 10 },
    eyebrow: { color: colors.oceanDeep, fontSize: 10, fontWeight: '800', letterSpacing: 1 },
    title: { color: colors.ink, fontSize: 16, fontWeight: '800' },
    subtitle: { color: colors.muted, fontSize: 12, lineHeight: 18 },
    form: { gap: 12, borderTopWidth: 1, borderTopColor: colors.line, paddingTop: 12 },
    fieldGroup: { gap: 5 },
    row: { flexDirection: 'row', gap: 10 },
    col: { flex: 1, minWidth: 0, gap: 5 },
    label: { color: colors.ink, fontSize: 12, fontWeight: '700' },
    sectionLabel: { color: colors.oceanDeep, fontSize: 10, fontWeight: '800', letterSpacing: 0.9, marginTop: 4 },
    input: {
      minHeight: 44,
      paddingHorizontal: 12,
      borderWidth: 1.5,
      borderColor: colors.line,
      borderRadius: 9,
      backgroundColor: colors.input,
      color: colors.ink,
      fontSize: 14,
    },
    tierRow: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', gap: 12 },
    tierLabel: { flex: 1, color: colors.ink, fontSize: 13, fontWeight: '700' },
    tierInput: {
      width: 110,
      minHeight: 42,
      paddingHorizontal: 12,
      borderWidth: 1.5,
      borderColor: colors.line,
      borderRadius: 9,
      backgroundColor: colors.input,
      color: colors.ink,
      fontSize: 14,
      textAlign: 'right',
    },
    errorText: { color: colors.critical, fontSize: 12 },
  });
}
