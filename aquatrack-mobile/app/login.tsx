import { type ComponentRef, useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import { Redirect, router } from 'expo-router';
import { MaterialCommunityIcons } from '@expo/vector-icons';
import {
  Image,
  Keyboard,
  KeyboardAvoidingView,
  Platform,
  Pressable,
  ScrollView,
  StyleSheet,
  Text,
  TextInput,
  View,
} from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';
import { api, errorMessage } from '@/api/client';
import { editConnection, useConnection } from '@/store/connection';
import { PrimaryButton } from '@/components/ui';
import { useColors } from '@/constants/theme';
import type { AppColors } from '@/constants/theme';
import { APP_VERSION_LABEL } from '@/constants/version';
import { useSessionStore, User } from '@/store/session';

type AuthResponse = { access: string; refresh: string; user: User };

type FieldKey =
  | 'firstName'
  | 'lastName'
  | 'householdName'
  | 'zone'
  | 'barangay'
  | 'municipality'
  | 'province'
  | 'email'
  | 'password';

export default function LoginScreen() {
  const colors = useColors();
  const styles = useMemo(() => createStyles(colors), [colors]);
  const hydrated = useSessionStore((state) => state.hydrated);
  const user = useSessionStore((state) => state.user);
  const setSession = useSessionStore((state) => state.setSession);
  const queryClient = useQueryClient();

  const [register, setRegister] = useState(false);
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [showPassword, setShowPassword] = useState(false);
  const [firstName, setFirstName] = useState('');
  const [lastName, setLastName] = useState('');
  const [householdName, setHouseholdName] = useState('My Home');
  const [zone, setZone] = useState('');
  const [barangay, setBarangay] = useState('');
  const [municipality, setMunicipality] = useState('');
  const [province, setProvince] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [focusedField, setFocusedField] = useState<FieldKey | null>(null);
  const [keyboardOpen, setKeyboardOpen] = useState(false);

  const scrollRef = useRef<ComponentRef<typeof ScrollView>>(null);
  const formYRef = useRef(0);
  const fieldYRef = useRef<Partial<Record<FieldKey, number>>>({});
  const focusedFieldRef = useRef<FieldKey | null>(null);
  const inputRefs = useRef<Partial<Record<FieldKey, ComponentRef<typeof TextInput> | null>>>({});
  const scrollTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  const scheduleScrollToField = useCallback((field: FieldKey, delay: number) => {
    if (scrollTimerRef.current) clearTimeout(scrollTimerRef.current);
    scrollTimerRef.current = setTimeout(() => {
      const fieldOffset = fieldYRef.current[field];
      if (fieldOffset === undefined) return;
      const targetY = Math.max(0, formYRef.current + fieldOffset - 96);
      scrollRef.current?.scrollTo({ y: targetY, animated: true });
    }, delay);
  }, []);

  useEffect(() => {
    const showEvent = Platform.OS === 'ios' ? 'keyboardWillShow' : 'keyboardDidShow';
    const hideEvent = Platform.OS === 'ios' ? 'keyboardWillHide' : 'keyboardDidHide';
    const onShow = Keyboard.addListener(showEvent, () => {
      setKeyboardOpen(true);
      if (focusedFieldRef.current) {
        scheduleScrollToField(focusedFieldRef.current, 80);
      }
    });
    const onHide = Keyboard.addListener(hideEvent, () => {
      setKeyboardOpen(false);
    });
    return () => {
      if (scrollTimerRef.current) clearTimeout(scrollTimerRef.current);
      onShow.remove();
      onHide.remove();
    };
  }, [scheduleScrollToField]);

  const handleFocus = useCallback((field: FieldKey) => {
    focusedFieldRef.current = field;
    setFocusedField(field);
    scheduleScrollToField(field, 120);
  }, [scheduleScrollToField]);

  const handleBlur = useCallback((field: FieldKey) => {
    if (focusedFieldRef.current === field) {
      focusedFieldRef.current = null;
      setFocusedField(null);
    }
  }, []);

  const focusNext = useCallback((next: FieldKey) => {
    inputRefs.current[next]?.focus();
  }, []);

  const switchMode = useCallback((nextRegister: boolean) => {
    Keyboard.dismiss();
    setRegister(nextRegister);
    setError('');
    setFocusedField(null);
    focusedFieldRef.current = null;
    scrollRef.current?.scrollTo({ y: 0, animated: true });
  }, []);

  if (hydrated && user) return <Redirect href="/(tabs)" />;

  const canSubmit = !busy && !!email.trim() && !!password && (!register || (!!firstName.trim() && !!lastName.trim()));

  async function submit() {
    if (!canSubmit) return;
    Keyboard.dismiss();
    setError('');
    setBusy(true);
    const generation = useConnection.getState().generation;
    try {
      const response = await api.post<AuthResponse>(register ? '/auth/register/' : '/auth/login/', register
        ? {
          email: email.trim(), password, first_name: firstName.trim(), last_name: lastName.trim(),
          household_name: householdName.trim() || 'My Home', zone: zone.trim(),
          barangay: barangay.trim(),
          municipality: municipality.trim(), province: province.trim(),
        }
        : { email: email.trim(), password });
      if (generation !== useConnection.getState().generation) return;
      queryClient.clear();
      await setSession(response.data.access, response.data.refresh, response.data.user);
      if (generation === useConnection.getState().generation) router.replace('/(tabs)');
    } catch (requestError) {
      setError(errorMessage(requestError));
    } finally {
      setBusy(false);
    }
  }

  const recordRowY = (fields: FieldKey[], y: number) => {
    for (const field of fields) fieldYRef.current[field] = y;
  };

  return (
    <SafeAreaView style={styles.safe}>
      <KeyboardAvoidingView style={styles.flex} behavior="padding">
        <ScrollView
          ref={scrollRef}
          style={styles.flex}
          contentContainerStyle={[
            styles.content,
            register && styles.contentRegister,
            keyboardOpen && styles.contentKeyboardOpen,
          ]}
          keyboardShouldPersistTaps="handled"
          keyboardDismissMode="none"
          automaticallyAdjustKeyboardInsets
          showsVerticalScrollIndicator={register}
        >
          <View style={register ? styles.headerCompact : styles.header}>
            <Image
              source={require('../assets/images/aquatrack-logo.png')}
              style={register ? styles.logoCompact : styles.logo}
              resizeMode="contain"
              accessibilityLabel="AquaTrack water logo"
            />
            <View style={register ? styles.headerTextCompact : undefined}>
              <Text style={register ? styles.brandCompact : styles.brand}>AquaTrack</Text>
              <Text style={register ? styles.subtitleCompact : styles.subtitle}>Your home water, in view.</Text>
            </View>
          </View>

          <View
            style={styles.form}
            onLayout={(event) => { formYRef.current = event.nativeEvent.layout.y; }}
          >
            <View style={styles.modeTabs} accessibilityRole="tablist">
              <Pressable
                accessibilityRole="tab"
                accessibilityState={{ selected: !register }}
                disabled={busy}
                onPress={() => switchMode(false)}
                style={[styles.modeTab, !register && styles.modeTabActive]}
              >
                <Text style={[styles.modeTabText, !register && styles.modeTabTextActive]}>Sign in</Text>
              </Pressable>
              <Pressable
                accessibilityRole="tab"
                accessibilityState={{ selected: register }}
                disabled={busy}
                onPress={() => switchMode(true)}
                style={[styles.modeTab, register && styles.modeTabActive]}
              >
                <Text style={[styles.modeTabText, register && styles.modeTabTextActive]}>Create account</Text>
              </Pressable>
            </View>

            <View style={styles.formHeader}>
              <Text style={styles.title}>{register ? 'Create your account' : 'Welcome back'}</Text>
              <Text style={styles.helper}>
                {register ? 'Set up your household water monitoring.' : 'Sign in to view your latest water readings.'}
              </Text>
            </View>

            {register && (
              <>
                <Text style={styles.sectionLabel}>PERSONAL DETAILS</Text>
                <View
                  style={styles.row}
                  onLayout={(event) => recordRowY(['firstName', 'lastName'], event.nativeEvent.layout.y)}
                >
                  <View style={styles.col}>
                    <Text style={styles.label}>First name *</Text>
                    <TextInput
                      ref={(node) => { inputRefs.current.firstName = node; }}
                      style={[styles.input, focusedField === 'firstName' && styles.inputFocused]}
                      placeholder="Juan"
                      placeholderTextColor={colors.muted}
                      value={firstName}
                      onChangeText={setFirstName}
                      autoCapitalize="words"
                      returnKeyType="next"
                      submitBehavior="submit"
                      onFocus={() => handleFocus('firstName')}
                      onBlur={() => handleBlur('firstName')}
                      onSubmitEditing={() => focusNext('lastName')}
                    />
                  </View>
                  <View style={styles.col}>
                    <Text style={styles.label}>Last name *</Text>
                    <TextInput
                      ref={(node) => { inputRefs.current.lastName = node; }}
                      style={[styles.input, focusedField === 'lastName' && styles.inputFocused]}
                      placeholder="Dela Cruz"
                      placeholderTextColor={colors.muted}
                      value={lastName}
                      onChangeText={setLastName}
                      autoCapitalize="words"
                      returnKeyType="next"
                      submitBehavior="submit"
                      onFocus={() => handleFocus('lastName')}
                      onBlur={() => handleBlur('lastName')}
                      onSubmitEditing={() => focusNext('householdName')}
                    />
                  </View>
                </View>

                <Text style={styles.sectionLabel}>HOUSEHOLD ADDRESS</Text>
                <View
                  style={styles.fieldGroup}
                  onLayout={(event) => recordRowY(['householdName'], event.nativeEvent.layout.y)}
                >
                  <Text style={styles.label}>Household name</Text>
                  <TextInput
                    ref={(node) => { inputRefs.current.householdName = node; }}
                    style={[styles.input, focusedField === 'householdName' && styles.inputFocused]}
                    placeholder="My Home"
                    placeholderTextColor={colors.muted}
                    value={householdName}
                    onChangeText={setHouseholdName}
                    returnKeyType="next"
                    submitBehavior="submit"
                    onFocus={() => handleFocus('householdName')}
                    onBlur={() => handleBlur('householdName')}
                    onSubmitEditing={() => focusNext('zone')}
                  />
                </View>

                <View
                  style={styles.row}
                  onLayout={(event) => recordRowY(['zone', 'barangay'], event.nativeEvent.layout.y)}
                >
                  <View style={styles.col}>
                    <Text style={styles.label}>Zone</Text>
                    <TextInput
                      ref={(node) => { inputRefs.current.zone = node; }}
                      style={[styles.input, focusedField === 'zone' && styles.inputFocused]}
                      placeholder="Zone / Purok"
                      placeholderTextColor={colors.muted}
                      value={zone}
                      onChangeText={setZone}
                      autoCapitalize="words"
                      returnKeyType="next"
                      submitBehavior="submit"
                      onFocus={() => handleFocus('zone')}
                      onBlur={() => handleBlur('zone')}
                      onSubmitEditing={() => focusNext('barangay')}
                    />
                  </View>
                  <View style={styles.col}>
                    <Text style={styles.label}>Barangay</Text>
                    <TextInput
                      ref={(node) => { inputRefs.current.barangay = node; }}
                      style={[styles.input, focusedField === 'barangay' && styles.inputFocused]}
                      placeholder="Barangay"
                      placeholderTextColor={colors.muted}
                      value={barangay}
                      onChangeText={setBarangay}
                      autoCapitalize="words"
                      returnKeyType="next"
                      submitBehavior="submit"
                      onFocus={() => handleFocus('barangay')}
                      onBlur={() => handleBlur('barangay')}
                      onSubmitEditing={() => focusNext('municipality')}
                    />
                  </View>
                </View>

                <View
                  style={styles.row}
                  onLayout={(event) => recordRowY(['municipality', 'province'], event.nativeEvent.layout.y)}
                >
                  <View style={styles.col}>
                    <Text style={styles.label}>Municipality / City</Text>
                    <TextInput
                      ref={(node) => { inputRefs.current.municipality = node; }}
                      style={[styles.input, focusedField === 'municipality' && styles.inputFocused]}
                      placeholder="City / Town"
                      placeholderTextColor={colors.muted}
                      value={municipality}
                      onChangeText={setMunicipality}
                      autoCapitalize="words"
                      returnKeyType="next"
                      submitBehavior="submit"
                      onFocus={() => handleFocus('municipality')}
                      onBlur={() => handleBlur('municipality')}
                      onSubmitEditing={() => focusNext('province')}
                    />
                  </View>
                  <View style={styles.col}>
                    <Text style={styles.label}>Province</Text>
                    <TextInput
                      ref={(node) => { inputRefs.current.province = node; }}
                      style={[styles.input, focusedField === 'province' && styles.inputFocused]}
                      placeholder="Province"
                      placeholderTextColor={colors.muted}
                      value={province}
                      onChangeText={setProvince}
                      autoCapitalize="words"
                      returnKeyType="next"
                      submitBehavior="submit"
                      onFocus={() => handleFocus('province')}
                      onBlur={() => handleBlur('province')}
                      onSubmitEditing={() => focusNext('email')}
                    />
                  </View>
                </View>

                <Text style={styles.sectionLabel}>ACCOUNT CREDENTIALS</Text>
              </>
            )}

            <View
              style={styles.fieldGroup}
              onLayout={(event) => recordRowY(['email'], event.nativeEvent.layout.y)}
            >
              <Text style={styles.label}>Email address{register ? ' *' : ''}</Text>
              <TextInput
                ref={(node) => { inputRefs.current.email = node; }}
                style={[styles.input, focusedField === 'email' && styles.inputFocused]}
                placeholder="you@example.com"
                placeholderTextColor={colors.muted}
                value={email}
                onChangeText={setEmail}
                autoCapitalize="none"
                autoCorrect={false}
                keyboardType="email-address"
                autoComplete="email"
                returnKeyType="next"
                submitBehavior="submit"
                onFocus={() => handleFocus('email')}
                onBlur={() => handleBlur('email')}
                onSubmitEditing={() => focusNext('password')}
              />
            </View>

            <View
              style={styles.fieldGroup}
              onLayout={(event) => recordRowY(['password'], event.nativeEvent.layout.y)}
            >
              <View style={styles.labelRow}>
                <Text style={styles.label}>Password{register ? ' *' : ''}</Text>
                {register && (
                  <Text style={[styles.hint, password.length >= 12 && styles.hintValid]}>
                    {password.length}/12+ chars
                  </Text>
                )}
              </View>
              <View style={[styles.passwordRow, focusedField === 'password' && styles.inputFocused]}>
                <TextInput
                  ref={(node) => { inputRefs.current.password = node; }}
                  style={styles.passwordInput}
                  placeholder={register ? 'At least 12 characters' : 'Enter your password'}
                  placeholderTextColor={colors.muted}
                  value={password}
                  onChangeText={setPassword}
                  secureTextEntry={!showPassword}
                  autoComplete={register ? 'new-password' : 'current-password'}
                  returnKeyType="done"
                  onFocus={() => handleFocus('password')}
                  onBlur={() => handleBlur('password')}
                  onSubmitEditing={() => void submit()}
                />
                <Pressable
                  accessibilityRole="button"
                  accessibilityLabel={showPassword ? 'Hide password' : 'Show password'}
                  accessibilityState={{ selected: showPassword }}
                  onPress={() => setShowPassword((visible) => !visible)}
                  style={styles.passwordToggle}
                >
                  <MaterialCommunityIcons
                    name={showPassword ? 'eye-off-outline' : 'eye-outline'}
                    size={21}
                    color={colors.muted}
                  />
                </Pressable>
              </View>
            </View>

            {!!error && (
              <View style={styles.errorBox}>
                <MaterialCommunityIcons name="alert-circle-outline" size={18} color={colors.critical} />
                <Text accessibilityRole="alert" style={styles.error}>{error}</Text>
              </View>
            )}

            <View style={styles.submitWrap}>
              <PrimaryButton
                label={busy ? 'Please wait…' : register ? 'Create account' : 'Sign in'}
                onPress={() => void submit()}
                disabled={!canSubmit}
              />
            </View>

            <Pressable disabled={busy} onPress={() => switchMode(!register)} style={styles.switchMode}>
              <Text style={styles.switchText}>
                {register ? 'Already have an account? ' : 'New to AquaTrack? '}
                <Text style={styles.switchLink}>{register ? 'Sign in' : 'Create account'}</Text>
              </Text>
            </Pressable>
          </View>

          <Pressable disabled={busy} onPress={editConnection} style={styles.connectionButton}>
            <MaterialCommunityIcons name="wifi" size={16} color={colors.ocean} />
            <Text style={styles.connectionText}>Connection settings</Text>
          </Pressable>
          <Text style={styles.footer}>AquaTrack {APP_VERSION_LABEL} · Water monitoring for your household</Text>
        </ScrollView>
      </KeyboardAvoidingView>
    </SafeAreaView>
  );
}

function createStyles(colors: AppColors) {
  return StyleSheet.create({
    flex: { flex: 1 },
    safe: { flex: 1, backgroundColor: colors.canvas },
    content: { flexGrow: 1, justifyContent: 'center', paddingHorizontal: 20, paddingTop: 20, paddingBottom: 32 },
    contentRegister: { justifyContent: 'flex-start', paddingTop: 14, paddingBottom: 40 },
    contentKeyboardOpen: { justifyContent: 'flex-start', paddingBottom: 48 },
    header: { marginBottom: 22 },
    headerCompact: { flexDirection: 'row', alignItems: 'center', gap: 12, marginBottom: 16 },
    headerTextCompact: { flex: 1 },
    logo: { width: 56, height: 62, marginBottom: 12 },
    logoCompact: { width: 40, height: 44 },
    brand: { color: colors.ink, fontSize: 28, fontWeight: '900' },
    brandCompact: { color: colors.ink, fontSize: 22, fontWeight: '900' },
    subtitle: { color: colors.muted, fontSize: 15, marginTop: 4 },
    subtitleCompact: { color: colors.muted, fontSize: 13, marginTop: 2 },
    form: {
      gap: 12,
      padding: 18,
      borderRadius: 14,
      borderWidth: 1,
      borderColor: colors.line,
      backgroundColor: colors.surface,
    },
    modeTabs: {
      flexDirection: 'row',
      padding: 4,
      borderRadius: 10,
      backgroundColor: colors.surfaceAlt,
      borderWidth: 1,
      borderColor: colors.line,
      gap: 4,
    },
    modeTab: {
      flex: 1,
      minHeight: 38,
      alignItems: 'center',
      justifyContent: 'center',
      borderRadius: 8,
    },
    modeTabActive: {
      backgroundColor: colors.surface,
      borderWidth: 1,
      borderColor: colors.line,
    },
    modeTabText: { color: colors.muted, fontSize: 13, fontWeight: '700' },
    modeTabTextActive: { color: colors.ocean, fontWeight: '800' },
    formHeader: { gap: 3, marginTop: 2 },
    title: { color: colors.ink, fontSize: 21, fontWeight: '800' },
    helper: { color: colors.muted, fontSize: 13, lineHeight: 18 },
    sectionLabel: {
      color: colors.oceanDeep,
      fontSize: 11,
      fontWeight: '800',
      letterSpacing: 0.9,
      marginTop: 6,
      marginBottom: -4,
    },
    row: { flexDirection: 'row', gap: 10 },
    col: { flex: 1, minWidth: 0, gap: 5 },
    fieldGroup: { gap: 5 },
    labelRow: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between' },
    label: { color: colors.ink, fontSize: 12, fontWeight: '700' },
    hint: { color: colors.muted, fontSize: 11, fontWeight: '600' },
    hintValid: { color: colors.positive },
    input: {
      minHeight: 46,
      paddingHorizontal: 13,
      borderWidth: 1.5,
      borderColor: colors.line,
      borderRadius: 10,
      backgroundColor: colors.input,
      color: colors.ink,
      fontSize: 15,
    },
    inputFocused: { borderColor: colors.ocean },
    passwordRow: {
      minHeight: 46,
      flexDirection: 'row',
      alignItems: 'center',
      borderWidth: 1.5,
      borderColor: colors.line,
      borderRadius: 10,
      backgroundColor: colors.input,
    },
    passwordInput: {
      minWidth: 0,
      minHeight: 44,
      flex: 1,
      paddingHorizontal: 13,
      color: colors.ink,
      fontSize: 15,
    },
    passwordToggle: {
      minHeight: 44,
      alignItems: 'center',
      justifyContent: 'center',
      paddingHorizontal: 13,
    },
    errorBox: {
      flexDirection: 'row',
      alignItems: 'center',
      gap: 8,
      padding: 11,
      borderRadius: 10,
      borderWidth: 1,
      borderColor: colors.criticalBorder,
      backgroundColor: colors.criticalLight,
    },
    error: { flex: 1, color: colors.critical, fontSize: 13, lineHeight: 18 },
    submitWrap: { marginTop: 4 },
    switchMode: { alignItems: 'center', paddingVertical: 6 },
    switchText: { color: colors.muted, fontSize: 13 },
    switchLink: { color: colors.ocean, fontWeight: '800' },
    connectionButton: {
      flexDirection: 'row',
      alignItems: 'center',
      justifyContent: 'center',
      gap: 6,
      paddingVertical: 12,
      marginTop: 4,
    },
    connectionText: { color: colors.ocean, fontSize: 13, fontWeight: '700' },
    footer: { marginTop: 8, color: colors.muted, textAlign: 'center', fontSize: 11 },
  });
}
