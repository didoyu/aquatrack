import { type ComponentRef, useCallback, useMemo, useRef, useState } from 'react';
import { MaterialCommunityIcons } from '@expo/vector-icons';
import {
  Alert as NativeAlert,
  Keyboard,
  KeyboardAvoidingView,
  Modal,
  Pressable,
  ScrollView,
  StyleSheet,
  Text,
  TextInput,
  View,
} from 'react-native';
import { api, errorMessage } from '@/api/client';
import { PrimaryButton } from '@/components/ui';
import { useColors } from '@/constants/theme';
import type { AppColors } from '@/constants/theme';
import { useConnection } from '@/store/connection';

type Props = {
  visible: boolean;
  onClose: () => void;
};

type FieldKey = 'current' | 'next' | 'confirm';

export function ChangePasswordModal({ visible, onClose }: Props) {
  const colors = useColors();
  const styles = useMemo(() => createStyles(colors), [colors]);

  const [oldPassword, setOldPassword] = useState('');
  const [newPassword, setNewPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const [showOld, setShowOld] = useState(false);
  const [showNew, setShowNew] = useState(false);
  const [showConfirm, setShowConfirm] = useState(false);
  const [focusedField, setFocusedField] = useState<FieldKey | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  const newInputRef = useRef<ComponentRef<typeof TextInput>>(null);
  const confirmInputRef = useRef<ComponentRef<typeof TextInput>>(null);

  const resetAndClose = useCallback(() => {
    Keyboard.dismiss();
    setOldPassword('');
    setNewPassword('');
    setConfirmPassword('');
    setShowOld(false);
    setShowNew(false);
    setShowConfirm(false);
    setFocusedField(null);
    setError('');
    setBusy(false);
    onClose();
  }, [onClose]);

  const mismatch = confirmPassword.length > 0 && newPassword !== confirmPassword;
  const sameAsCurrent = newPassword.length > 0 && oldPassword.length > 0 && newPassword === oldPassword;
  const canSubmit = !busy
    && oldPassword.length > 0
    && newPassword.length >= 12
    && confirmPassword === newPassword
    && !sameAsCurrent;

  const submit = async () => {
    if (busy) return;
    if (!oldPassword) {
      setError('Enter your current password.');
      return;
    }
    if (newPassword.length < 12) {
      setError('New password must be at least 12 characters.');
      return;
    }
    if (newPassword === oldPassword) {
      setError('New password must be different from your current password.');
      return;
    }
    if (newPassword !== confirmPassword) {
      setError('New password and confirmation do not match.');
      return;
    }

    Keyboard.dismiss();
    setError('');
    setBusy(true);
    const generation = useConnection.getState().generation;
    try {
      await api.post('/auth/change-password/', {
        old_password: oldPassword,
        new_password: newPassword,
      });
      if (generation !== useConnection.getState().generation) return;
      resetAndClose();
      NativeAlert.alert('Password updated', 'Your password has been changed successfully.');
    } catch (requestError) {
      if (generation !== useConnection.getState().generation) return;
      setError(errorMessage(requestError));
      setBusy(false);
    }
  };

  return (
    <Modal
      visible={visible}
      transparent
      animationType="fade"
      onRequestClose={() => { if (!busy) resetAndClose(); }}
    >
      <KeyboardAvoidingView style={styles.overlay} behavior="padding">
        <Pressable
          accessibilityRole="button"
          accessibilityLabel="Close change password dialog"
          style={StyleSheet.absoluteFill}
          disabled={busy}
          onPress={resetAndClose}
        />
        <ScrollView
          contentContainerStyle={styles.scrollContent}
          keyboardShouldPersistTaps="handled"
          showsVerticalScrollIndicator={false}
        >
          <View style={styles.card}>
            <View style={styles.header}>
              <View style={styles.headerText}>
                <Text style={styles.title}>Change password</Text>
                <Text style={styles.subtitle}>Use a strong password of at least 12 characters.</Text>
              </View>
              <Pressable
                accessibilityRole="button"
                accessibilityLabel="Close"
                disabled={busy}
                onPress={resetAndClose}
                hitSlop={8}
              >
                <MaterialCommunityIcons name="close" size={22} color={colors.muted} />
              </Pressable>
            </View>

            <View style={styles.fieldGroup}>
              <Text style={styles.label}>Current password</Text>
              <View style={[styles.passwordRow, focusedField === 'current' && styles.inputFocused]}>
                <TextInput
                  style={styles.passwordInput}
                  placeholder="Enter current password"
                  placeholderTextColor={colors.muted}
                  value={oldPassword}
                  onChangeText={(value) => { setOldPassword(value); if (error) setError(''); }}
                  secureTextEntry={!showOld}
                  autoCapitalize="none"
                  autoCorrect={false}
                  autoComplete="current-password"
                  returnKeyType="next"
                  submitBehavior="submit"
                  editable={!busy}
                  onFocus={() => setFocusedField('current')}
                  onBlur={() => setFocusedField((current) => (current === 'current' ? null : current))}
                  onSubmitEditing={() => newInputRef.current?.focus()}
                />
                <Pressable
                  accessibilityRole="button"
                  accessibilityLabel={showOld ? 'Hide current password' : 'Show current password'}
                  onPress={() => setShowOld((value) => !value)}
                  style={styles.eyeButton}
                >
                  <MaterialCommunityIcons
                    name={showOld ? 'eye-off-outline' : 'eye-outline'}
                    size={20}
                    color={colors.muted}
                  />
                </Pressable>
              </View>
            </View>

            <View style={styles.fieldGroup}>
              <View style={styles.labelRow}>
                <Text style={styles.label}>New password</Text>
                <Text style={[styles.hint, newPassword.length >= 12 && styles.hintValid]}>
                  {newPassword.length}/12+ chars
                </Text>
              </View>
              <View style={[styles.passwordRow, focusedField === 'next' && styles.inputFocused]}>
                <TextInput
                  ref={newInputRef}
                  style={styles.passwordInput}
                  placeholder="At least 12 characters"
                  placeholderTextColor={colors.muted}
                  value={newPassword}
                  onChangeText={(value) => { setNewPassword(value); if (error) setError(''); }}
                  secureTextEntry={!showNew}
                  autoCapitalize="none"
                  autoCorrect={false}
                  autoComplete="new-password"
                  returnKeyType="next"
                  submitBehavior="submit"
                  editable={!busy}
                  onFocus={() => setFocusedField('next')}
                  onBlur={() => setFocusedField((current) => (current === 'next' ? null : current))}
                  onSubmitEditing={() => confirmInputRef.current?.focus()}
                />
                <Pressable
                  accessibilityRole="button"
                  accessibilityLabel={showNew ? 'Hide new password' : 'Show new password'}
                  onPress={() => setShowNew((value) => !value)}
                  style={styles.eyeButton}
                >
                  <MaterialCommunityIcons
                    name={showNew ? 'eye-off-outline' : 'eye-outline'}
                    size={20}
                    color={colors.muted}
                  />
                </Pressable>
              </View>
              {sameAsCurrent && (
                <Text style={styles.fieldWarning}>New password must differ from your current password.</Text>
              )}
            </View>

            <View style={styles.fieldGroup}>
              <Text style={styles.label}>Confirm new password</Text>
              <View style={[styles.passwordRow, focusedField === 'confirm' && styles.inputFocused]}>
                <TextInput
                  ref={confirmInputRef}
                  style={styles.passwordInput}
                  placeholder="Re-enter new password"
                  placeholderTextColor={colors.muted}
                  value={confirmPassword}
                  onChangeText={(value) => { setConfirmPassword(value); if (error) setError(''); }}
                  secureTextEntry={!showConfirm}
                  autoCapitalize="none"
                  autoCorrect={false}
                  autoComplete="new-password"
                  returnKeyType="done"
                  editable={!busy}
                  onFocus={() => setFocusedField('confirm')}
                  onBlur={() => setFocusedField((current) => (current === 'confirm' ? null : current))}
                  onSubmitEditing={() => void submit()}
                />
                <Pressable
                  accessibilityRole="button"
                  accessibilityLabel={showConfirm ? 'Hide confirm password' : 'Show confirm password'}
                  onPress={() => setShowConfirm((value) => !value)}
                  style={styles.eyeButton}
                >
                  <MaterialCommunityIcons
                    name={showConfirm ? 'eye-off-outline' : 'eye-outline'}
                    size={20}
                    color={colors.muted}
                  />
                </Pressable>
              </View>
              {mismatch && <Text style={styles.fieldWarning}>Passwords do not match.</Text>}
            </View>

            {!!error && (
              <View style={styles.errorBox}>
                <MaterialCommunityIcons name="alert-circle-outline" size={18} color={colors.critical} />
                <Text accessibilityRole="alert" style={styles.errorText}>{error}</Text>
              </View>
            )}

            <View style={styles.actions}>
              <PrimaryButton
                label={busy ? 'Updating…' : 'Update password'}
                onPress={() => void submit()}
                disabled={!canSubmit}
              />
              <Pressable
                accessibilityRole="button"
                disabled={busy}
                onPress={resetAndClose}
                style={styles.cancelButton}
              >
                <Text style={styles.cancelText}>Cancel</Text>
              </Pressable>
            </View>
          </View>
        </ScrollView>
      </KeyboardAvoidingView>
    </Modal>
  );
}

function createStyles(colors: AppColors) {
  return StyleSheet.create({
    overlay: {
      flex: 1,
      backgroundColor: 'rgba(7, 24, 31, 0.5)',
    },
    scrollContent: {
      flexGrow: 1,
      justifyContent: 'center',
      padding: 20,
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
      gap: 14,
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
    headerText: { flex: 1, gap: 3 },
    title: { color: colors.ink, fontSize: 19, fontWeight: '800' },
    subtitle: { color: colors.muted, fontSize: 13, lineHeight: 18 },
    fieldGroup: { gap: 5 },
    labelRow: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between' },
    label: { color: colors.ink, fontSize: 12, fontWeight: '700' },
    hint: { color: colors.muted, fontSize: 11, fontWeight: '600' },
    hintValid: { color: colors.positive },
    passwordRow: {
      minHeight: 46,
      flexDirection: 'row',
      alignItems: 'center',
      borderWidth: 1.5,
      borderColor: colors.line,
      borderRadius: 10,
      backgroundColor: colors.input,
    },
    inputFocused: { borderColor: colors.ocean },
    passwordInput: {
      minWidth: 0,
      minHeight: 44,
      flex: 1,
      paddingHorizontal: 13,
      color: colors.ink,
      fontSize: 15,
    },
    eyeButton: {
      minHeight: 44,
      alignItems: 'center',
      justifyContent: 'center',
      paddingHorizontal: 12,
    },
    fieldWarning: { color: colors.critical, fontSize: 12 },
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
    errorText: { flex: 1, color: colors.critical, fontSize: 13, lineHeight: 18 },
    actions: { gap: 8, marginTop: 2 },
    cancelButton: { minHeight: 40, alignItems: 'center', justifyContent: 'center' },
    cancelText: { color: colors.muted, fontSize: 13, fontWeight: '700' },
  });
}
