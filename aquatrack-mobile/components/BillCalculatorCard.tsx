import { useEffect, useMemo, useState } from 'react';
import { MaterialCommunityIcons } from '@expo/vector-icons';
import { Keyboard, Pressable, StyleSheet, Text, TextInput, View } from 'react-native';
import Animated, {
  Easing,
  useAnimatedStyle,
  useSharedValue,
  withSequence,
  withTiming,
} from 'react-native-reanimated';
import { api, errorMessage } from '@/api/client';
import { Card, Pill, PrimaryButton } from '@/components/ui';
import { useColors } from '@/constants/theme';
import type { AppColors } from '@/constants/theme';
import type { BillCalculation } from '@/models/types';
import { formatMoney, formatNumber } from '@/utils/format';

type Props = {
  deviceCubicMeters: number;
  deviceCurrentBill: number;
};

type Unit = 'cum' | 'liters';
type FieldKey = 'usage' | 'actualBill' | 'rateIncrease';

function parseNonNegative(raw: string): number | null {
  const cleaned = raw.trim().replace(/,/g, '');
  if (!cleaned) return null;
  const value = Number(cleaned);
  if (!Number.isFinite(value) || value < 0) return Number.NaN;
  return value;
}

export function BillCalculatorCard({ deviceCubicMeters, deviceCurrentBill }: Props) {
  const colors = useColors();
  const styles = useMemo(() => createStyles(colors), [colors]);

  const [unit, setUnit] = useState<Unit>('cum');
  const [usageInput, setUsageInput] = useState('');
  const [actualBillInput, setActualBillInput] = useState('');
  const [rateIncreaseInput, setRateIncreaseInput] = useState('');
  const [focusedField, setFocusedField] = useState<FieldKey | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [result, setResult] = useState<BillCalculation | null>(null);
  const [calcRunId, setCalcRunId] = useState(0);
  const [calculatedAt, setCalculatedAt] = useState('');

  const resultScale = useSharedValue(1);
  const resultOpacity = useSharedValue(1);

  useEffect(() => {
    if (calcRunId === 0) return;
    resultScale.value = 0.96;
    resultOpacity.value = 0.55;
    resultScale.value = withSequence(
      withTiming(1.02, { duration: 150, easing: Easing.out(Easing.cubic) }),
      withTiming(1, { duration: 180, easing: Easing.inOut(Easing.cubic) }),
    );
    resultOpacity.value = withTiming(1, { duration: 220, easing: Easing.out(Easing.cubic) });
  }, [calcRunId, resultScale, resultOpacity]);

  const animatedResultStyle = useAnimatedStyle(() => ({
    opacity: resultOpacity.value,
    transform: [{ scale: resultScale.value }],
  }));

  const fillFromDevice = () => {
    setError('');
    if (unit === 'cum') {
      setUsageInput(deviceCubicMeters.toFixed(3));
    } else {
      setUsageInput(Math.round(deviceCubicMeters * 1000).toString());
    }
  };

  const switchUnit = (nextUnit: Unit) => {
    if (nextUnit === unit) return;
    const current = parseNonNegative(usageInput);
    if (current !== null && !Number.isNaN(current)) {
      setUsageInput(nextUnit === 'liters' ? Math.round(current * 1000).toString() : (current / 1000).toFixed(3));
    }
    setUnit(nextUnit);
  };

  const calculate = async () => {
    Keyboard.dismiss();
    setError('');

    const parsedUsage = parseNonNegative(usageInput);
    if (parsedUsage === null || Number.isNaN(parsedUsage)) {
      setError(`Enter a valid ${unit === 'cum' ? 'cubic meter (cu.m)' : 'liter (L)'} amount.`);
      return;
    }

    const parsedActual = parseNonNegative(actualBillInput);
    if (Number.isNaN(parsedActual)) {
      setError('Actual COWD bill must be a valid non-negative number.');
      return;
    }

    const parsedIncrease = parseNonNegative(rateIncreaseInput);
    if (Number.isNaN(parsedIncrease) || (parsedIncrease !== null && parsedIncrease > 500)) {
      setError('Rate increase (%) must be between 0 and 500.');
      return;
    }

    const cubicMeters = unit === 'liters' ? parsedUsage / 1000 : parsedUsage;
    setBusy(true);
    try {
      const response = await api.get<BillCalculation>(`/billing/calculate/?cubic_meters=${encodeURIComponent(cubicMeters.toFixed(4))}`);
      setResult(response.data);
      setCalculatedAt(new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' }));
      setCalcRunId((id) => id + 1);
    } catch (requestError) {
      setError(errorMessage(requestError));
    } finally {
      setBusy(false);
    }
  };

  const parsedActual = parseNonNegative(actualBillInput);
  const validActual = parsedActual !== null && !Number.isNaN(parsedActual) ? parsedActual : null;
  const parsedIncrease = parseNonNegative(rateIncreaseInput);
  const increasePct = parsedIncrease !== null && !Number.isNaN(parsedIncrease) ? parsedIncrease : 0;

  const baseTotal = result ? Number(result.total) : null;
  const adjustedTotal = baseTotal !== null ? baseTotal * (1 + increasePct / 100) : null;
  const diffVsDevice = adjustedTotal !== null ? adjustedTotal - Number(deviceCurrentBill) : null;
  const diffVsActual = adjustedTotal !== null && validActual !== null ? validActual - adjustedTotal : null;

  return (
    <Card style={styles.card}>
      <View style={styles.headingRow}>
        <View style={styles.headingText}>
          <Text style={styles.title}>Manual COWD Bill Calculator</Text>
          <Text style={styles.subtitle}>
            Enter your own consumption to check COWD tariff accuracy or preview a rate increase.
          </Text>
        </View>
        <MaterialCommunityIcons name="calculator-variant-outline" size={22} color={colors.ocean} />
      </View>

      <View style={styles.unitRow}>
        <View style={styles.unitTabs}>
          <Pressable
            accessibilityRole="button"
            accessibilityState={{ selected: unit === 'cum' }}
            onPress={() => switchUnit('cum')}
            style={[styles.unitTab, unit === 'cum' && styles.unitTabActive]}
          >
            <Text style={[styles.unitTabText, unit === 'cum' && styles.unitTabTextActive]}>cu.m</Text>
          </Pressable>
          <Pressable
            accessibilityRole="button"
            accessibilityState={{ selected: unit === 'liters' }}
            onPress={() => switchUnit('liters')}
            style={[styles.unitTab, unit === 'liters' && styles.unitTabActive]}
          >
            <Text style={[styles.unitTabText, unit === 'liters' && styles.unitTabTextActive]}>Liters</Text>
          </Pressable>
        </View>
        <Pressable accessibilityRole="button" onPress={fillFromDevice} style={styles.quickFill}>
          <Text style={styles.quickFillText}>Use device total</Text>
        </Pressable>
      </View>

      <View style={styles.fieldGroup}>
        <Text style={styles.label}>Water consumption ({unit === 'cum' ? 'cu.m' : 'Liters'})</Text>
        <TextInput
          style={[styles.input, focusedField === 'usage' && styles.inputFocused]}
          placeholder={unit === 'cum' ? 'e.g. 15' : 'e.g. 15000'}
          placeholderTextColor={colors.muted}
          value={usageInput}
          onChangeText={(value) => { setUsageInput(value); if (error) setError(''); }}
          keyboardType="decimal-pad"
          returnKeyType="done"
          onFocus={() => setFocusedField('usage')}
          onBlur={() => setFocusedField((current) => (current === 'usage' ? null : current))}
          onSubmitEditing={() => void calculate()}
        />
      </View>

      <View style={styles.twoCol}>
        <View style={styles.col}>
          <Text style={styles.label}>Actual COWD bill (₱, optional)</Text>
          <TextInput
            style={[styles.input, focusedField === 'actualBill' && styles.inputFocused]}
            placeholder="e.g. 371.15"
            placeholderTextColor={colors.muted}
            value={actualBillInput}
            onChangeText={(value) => { setActualBillInput(value); if (error) setError(''); }}
            keyboardType="decimal-pad"
            returnKeyType="done"
            onFocus={() => setFocusedField('actualBill')}
            onBlur={() => setFocusedField((current) => (current === 'actualBill' ? null : current))}
          />
        </View>
        <View style={styles.col}>
          <Text style={styles.label}>COWD rate increase (%, opt.)</Text>
          <TextInput
            style={[styles.input, focusedField === 'rateIncrease' && styles.inputFocused]}
            placeholder="0"
            placeholderTextColor={colors.muted}
            value={rateIncreaseInput}
            onChangeText={(value) => { setRateIncreaseInput(value); if (error) setError(''); }}
            keyboardType="decimal-pad"
            returnKeyType="done"
            onFocus={() => setFocusedField('rateIncrease')}
            onBlur={() => setFocusedField((current) => (current === 'rateIncrease' ? null : current))}
          />
        </View>
      </View>

      {!!error && (
        <View style={styles.errorBox}>
          <MaterialCommunityIcons name="alert-circle-outline" size={17} color={colors.critical} />
          <Text accessibilityRole="alert" style={styles.errorText}>{error}</Text>
        </View>
      )}

      <PrimaryButton
        label={busy ? 'Calculating…' : 'Calculate COWD bill'}
        onPress={() => void calculate()}
        disabled={busy || !usageInput.trim()}
      />

      {result && baseTotal !== null && adjustedTotal !== null && (
        <Animated.View style={[styles.resultBox, animatedResultStyle]}>
          {!!calculatedAt && (
            <View style={styles.updatedRow}>
              <MaterialCommunityIcons name="check-circle-outline" size={14} color={colors.positive} />
              <Text style={styles.updatedText}>Calculated at {calculatedAt}</Text>
            </View>
          )}
          <View style={styles.resultHeader}>
            <View style={{ flex: 1 }}>
              <Text style={styles.resultCaption}>
                {increasePct > 0
                  ? `Estimated bill (+${formatNumber(increasePct, 1)}% COWD adjustment)`
                  : `Calculated COWD bill (${formatNumber(result.cubic_meters, 3)} cu.m)`}
              </Text>
              <Text style={styles.resultTotal}>{formatMoney(adjustedTotal)}</Text>
              {increasePct > 0 && (
                <Text style={styles.metaText}>
                  Current tariff ({result.schedule}): {formatMoney(baseTotal)}
                </Text>
              )}
            </View>
            {diffVsDevice !== null && (
              <Pill
                label={Math.abs(diffVsDevice) < 1 ? 'Matches device' : `${diffVsDevice > 0 ? '+' : '-'}${formatMoney(Math.abs(diffVsDevice))} vs device`}
                tone={Math.abs(diffVsDevice) < 1 ? 'positive' : 'warning'}
              />
            )}
          </View>

          <View style={styles.compareRow}>
            <View style={styles.compareCell}>
              <Text style={styles.compareLabel}>Device recorded</Text>
              <Text style={styles.compareValue}>{formatMoney(deviceCurrentBill)}</Text>
              <Text style={styles.metaText}>{formatNumber(deviceCubicMeters, 3)} cu.m</Text>
            </View>
            <View style={styles.compareCell}>
              <Text style={styles.compareLabel}>Manual calculation</Text>
              <Text style={styles.compareValue}>{formatMoney(adjustedTotal)}</Text>
              <Text style={styles.metaText}>{formatNumber(result.cubic_meters, 3)} cu.m</Text>
            </View>
          </View>

          {validActual !== null && diffVsActual !== null && (
            <View style={[styles.actualBanner, Math.abs(diffVsActual) < 1 ? styles.actualBannerOk : styles.actualBannerDiff]}>
              <Text style={styles.actualTitle}>
                Paper COWD bill ({formatMoney(validActual)}):{' '}
                {Math.abs(diffVsActual) < 1
                  ? 'Consistent with calculated bill'
                  : `${diffVsActual > 0 ? '+' : '-'}${formatMoney(Math.abs(diffVsActual))} difference`}
              </Text>
            </View>
          )}

          <View style={styles.breakdownList}>
            {result.breakdown.map((item, index) => (
              <View key={`${item.label}-${index}`} style={styles.breakdownRow}>
                <View style={{ flex: 1 }}>
                  <Text style={styles.breakdownLabel}>{item.label}</Text>
                  <Text style={styles.metaText}>
                    {formatNumber(item.cubic_meters, 2)} cu.m{item.rate ? ` · ${formatMoney(item.rate)}/cu.m` : ''}
                  </Text>
                </View>
                <Text style={styles.breakdownAmount}>{formatMoney(item.amount)}</Text>
              </View>
            ))}
          </View>
        </Animated.View>
      )}
    </Card>
  );
}

function createStyles(colors: AppColors) {
  return StyleSheet.create({
    card: { gap: 12 },
    headingRow: { flexDirection: 'row', alignItems: 'flex-start', justifyContent: 'space-between', gap: 10 },
    headingText: { flex: 1, gap: 3 },
    title: { color: colors.ink, fontSize: 16, fontWeight: '800' },
    subtitle: { color: colors.muted, fontSize: 12, lineHeight: 18 },
    unitRow: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', gap: 10 },
    unitTabs: {
      flexDirection: 'row',
      padding: 3,
      borderRadius: 9,
      backgroundColor: colors.surfaceAlt,
      borderWidth: 1,
      borderColor: colors.line,
      gap: 3,
    },
    unitTab: { paddingHorizontal: 14, paddingVertical: 6, borderRadius: 7 },
    unitTabActive: { backgroundColor: colors.surface, borderWidth: 1, borderColor: colors.line },
    unitTabText: { color: colors.muted, fontSize: 12, fontWeight: '700' },
    unitTabTextActive: { color: colors.ocean, fontWeight: '800' },
    quickFill: { paddingHorizontal: 10, paddingVertical: 6, borderRadius: 8, backgroundColor: colors.aquaLight },
    quickFillText: { color: colors.ocean, fontSize: 12, fontWeight: '700' },
    fieldGroup: { gap: 5 },
    twoCol: { flexDirection: 'row', gap: 10 },
    col: { flex: 1, minWidth: 0, gap: 5 },
    label: { color: colors.ink, fontSize: 12, fontWeight: '700' },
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
    inputFocused: { borderColor: colors.ocean },
    errorBox: {
      flexDirection: 'row',
      alignItems: 'center',
      gap: 7,
      padding: 10,
      borderRadius: 9,
      borderWidth: 1,
      borderColor: colors.criticalBorder,
      backgroundColor: colors.criticalLight,
    },
    errorText: { flex: 1, color: colors.critical, fontSize: 12 },
    resultBox: {
      gap: 10,
      padding: 13,
      borderRadius: 10,
      borderWidth: 1.5,
      borderColor: colors.ocean,
      backgroundColor: colors.surfaceAlt,
    },
    updatedRow: { flexDirection: 'row', alignItems: 'center', gap: 5 },
    updatedText: { color: colors.positive, fontSize: 11, fontWeight: '700' },
    resultHeader: { flexDirection: 'row', alignItems: 'flex-start', justifyContent: 'space-between', gap: 8 },
    resultCaption: { color: colors.muted, fontSize: 12, fontWeight: '600' },
    resultTotal: { color: colors.ink, fontSize: 24, fontWeight: '900', marginTop: 2 },
    metaText: { color: colors.muted, fontSize: 11, marginTop: 2 },
    compareRow: { flexDirection: 'row', gap: 8 },
    compareCell: {
      flex: 1,
      padding: 10,
      borderRadius: 8,
      borderWidth: 1,
      borderColor: colors.line,
      backgroundColor: colors.surface,
    },
    compareLabel: { color: colors.muted, fontSize: 11, fontWeight: '700' },
    compareValue: { color: colors.ink, fontSize: 15, fontWeight: '800', marginTop: 3 },
    actualBanner: { padding: 10, borderRadius: 8, borderWidth: 1 },
    actualBannerOk: { backgroundColor: colors.positiveLight, borderColor: colors.positiveBorder },
    actualBannerDiff: { backgroundColor: colors.warningLight, borderColor: colors.warningBorder },
    actualTitle: { color: colors.ink, fontSize: 12, fontWeight: '700' },
    breakdownList: { borderTopWidth: 1, borderTopColor: colors.line, paddingTop: 6 },
    breakdownRow: {
      flexDirection: 'row',
      justifyContent: 'space-between',
      alignItems: 'center',
      gap: 10,
      paddingVertical: 7,
      borderBottomWidth: 1,
      borderBottomColor: colors.line,
    },
    breakdownLabel: { color: colors.ink, fontSize: 12, fontWeight: '700' },
    breakdownAmount: { color: colors.ink, fontSize: 12, fontWeight: '800' },
  });
}
