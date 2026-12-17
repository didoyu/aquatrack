import { type ComponentRef, ReactNode, useEffect, useRef } from 'react';
import { ActivityIndicator, Image, KeyboardAvoidingView, Pressable, RefreshControlProps, ScrollView, StyleProp, StyleSheet, Text, View, ViewStyle } from 'react-native';
import { useIsFocused, useNavigation } from 'expo-router';
import { SafeAreaView } from 'react-native-safe-area-context';
import { MaterialCommunityIcons } from '@expo/vector-icons';
import { AppMenuButton } from '@/components/AppMenu';
import { useColors } from '@/constants/theme';

export function Page({ children, refreshControl }: { children: ReactNode; refreshControl?: React.ReactElement<RefreshControlProps> }) {
  const colors = useColors();
  const scrollRef = useRef<ComponentRef<typeof ScrollView>>(null);
  const focused = useIsFocused();
  const navigation = useNavigation();

  useEffect(() => {
    if (focused) {
      scrollRef.current?.scrollTo({ y: 0, animated: false });
    }
  }, [focused]);

  useEffect(() => {
    const unsubscribe = (navigation as { addListener?: (event: string, cb: () => void) => () => void })
      .addListener?.('tabPress', () => {
        scrollRef.current?.scrollTo({ y: 0, animated: true });
      });
    return () => { unsubscribe?.(); };
  }, [navigation]);

  return <SafeAreaView style={[styles.safe, { backgroundColor: colors.canvas }]} edges={['top']}>
    <KeyboardAvoidingView style={styles.safe} behavior="padding">
      <ScrollView ref={scrollRef} contentContainerStyle={styles.page} refreshControl={refreshControl} keyboardShouldPersistTaps="handled" automaticallyAdjustKeyboardInsets>{children}</ScrollView>
    </KeyboardAvoidingView>
  </SafeAreaView>;
}

export function PageHeading({ title, subtitle, eyebrow, action }: { title: string; subtitle?: string; eyebrow?: string; action?: ReactNode }) {
  const colors = useColors();
  return <View style={styles.heading}>
    <View style={styles.menuWrap}><AppMenuButton /></View>
    <View style={{ flex: 1 }}>
      {eyebrow && (
        <View style={styles.eyebrowRow}>
          <Image source={require('../assets/images/aquatrack-logo.png')} style={styles.eyebrowLogo} resizeMode="contain" accessibilityIgnoresInvertColors />
          <Text style={[styles.eyebrow, { color: colors.oceanDeep }]}>{eyebrow}</Text>
        </View>
      )}
      <Text style={[styles.title, { color: colors.ink }]}>{title}</Text>
      {subtitle && <Text style={[styles.subtitle, { color: colors.muted }]}>{subtitle}</Text>}
    </View>
    {action}
  </View>;
}

export function Card({ children, style }: { children: ReactNode; style?: StyleProp<ViewStyle> }) {
  const colors = useColors();
  return <View style={[styles.card, { borderColor: colors.line, backgroundColor: colors.surface }, style]}>{children}</View>;
}

export function StatCard({ label, value, icon, highlight = false, caption }: { label: string; value: string; icon: keyof typeof MaterialCommunityIcons.glyphMap; highlight?: boolean; caption?: string }) {
  const colors = useColors();
  return <View style={[styles.stat, { borderColor: highlight ? colors.ocean : colors.line, backgroundColor: highlight ? colors.ocean : colors.surface }]}>
    <MaterialCommunityIcons name={icon} size={20} color={highlight ? '#d6faff' : colors.oceanDeep} />
    <Text style={[styles.statLabel, { color: highlight ? '#d6faff' : colors.muted }]}>{label}</Text>
    <Text adjustsFontSizeToFit numberOfLines={1} style={[styles.statValue, { color: highlight ? '#ffffff' : colors.ink }]}>{value}</Text>
    {caption && <Text style={[styles.statCaption, { color: highlight ? '#d6faff' : colors.muted }]}>{caption}</Text>}
  </View>;
}

export function Pill({ label, tone = 'neutral' }: { label: string; tone?: 'neutral' | 'positive' | 'warning' | 'critical' }) {
  const colors = useColors();
  const backgroundColor = tone === 'positive' ? colors.positiveLight : tone === 'warning' ? colors.warningLight : tone === 'critical' ? colors.criticalLight : colors.neutralLight;
  const textColor = tone === 'positive' ? colors.positive : tone === 'warning' ? colors.warning : tone === 'critical' ? colors.critical : colors.muted;
  return <View style={[styles.pill, { backgroundColor }]}><Text style={[styles.pillText, { color: textColor }]}>{label}</Text></View>;
}

export function PrimaryButton({ label, onPress, disabled = false }: { label: string; onPress: () => void; disabled?: boolean }) {
  const colors = useColors();
  return <Pressable accessibilityRole="button" onPress={onPress} disabled={disabled} style={({ pressed }) => [styles.primaryButton, { backgroundColor: colors.ocean }, (pressed || disabled) && { opacity: .75 }]}><Text style={styles.primaryButtonText}>{label}</Text></Pressable>;
}

export function LoadingState({ label }: { label: string }) {
  const colors = useColors();
  return <SafeAreaView style={[styles.loading, { backgroundColor: colors.canvas }]}><ActivityIndicator color={colors.oceanDeep} size="large" /><Text style={[styles.subtitle, { color: colors.muted }]}>{label}</Text></SafeAreaView>;
}
export function ErrorState({ message, onRetry }: { message: string; onRetry: () => void }) {
  const colors = useColors();
  return <SafeAreaView style={[styles.loading, { backgroundColor: colors.canvas }]}><MaterialCommunityIcons name="cloud-alert-outline" size={32} color={colors.critical} /><Text style={[styles.errorText, { color: colors.critical }]}>{message}</Text><Pressable accessibilityRole="button" onPress={onRetry}><Text style={{ color: colors.oceanDeep, fontWeight: '700' }}>Try again</Text></Pressable></SafeAreaView>;
}

const styles = StyleSheet.create({
  safe: { flex: 1 },
  page: { paddingHorizontal: 18, paddingTop: 18, paddingBottom: 28, gap: 14 },
  heading: { flexDirection: 'row', alignItems: 'flex-start', gap: 10, marginBottom: 3 },
  menuWrap: { marginTop: 2 },
  eyebrowRow: { flexDirection: 'row', alignItems: 'center', gap: 5, marginBottom: 4 },
  eyebrowLogo: { width: 15, height: 15 },
  eyebrow: { fontSize: 10, fontWeight: '800', letterSpacing: 1.1 },
  title: { fontSize: 25, fontWeight: '800' },
  subtitle: { fontSize: 13, lineHeight: 19, marginTop: 4 },
  card: { padding: 16, borderRadius: 10, borderWidth: 1 },
  stat: { flexGrow: 1, flexBasis: '47%', minWidth: 145, minHeight: 120, padding: 14, borderRadius: 10, borderWidth: 1, justifyContent: 'space-between' },
  statLabel: { fontSize: 12, fontWeight: '600', marginTop: 8 },
  statValue: { fontSize: 19, fontWeight: '800', marginTop: 3 },
  statCaption: { fontSize: 9, lineHeight: 13, marginTop: 4 },
  pill: { alignSelf: 'flex-start', borderRadius: 99, paddingHorizontal: 9, paddingVertical: 5 },
  pillText: { fontSize: 11, fontWeight: '700', textTransform: 'capitalize' },
  primaryButton: { minHeight: 44, alignItems: 'center', justifyContent: 'center', borderRadius: 8, paddingHorizontal: 16 },
  primaryButtonText: { color: '#ffffff', fontWeight: '800', fontSize: 14 },
  loading: { flex: 1, alignItems: 'center', justifyContent: 'center', gap: 12, padding: 24 },
  errorText: { textAlign: 'center', fontSize: 14 },
});