import { useState } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import { MaterialCommunityIcons } from '@expo/vector-icons';
import { Alert as NativeAlert, Modal, Pressable, StyleSheet, Switch, Text, View } from 'react-native';
import { errorMessage } from '@/api/client';
import { ChangePasswordModal } from '@/components/ChangePasswordModal';
import { UpdateModal } from '@/components/UpdateModal';
import { editConnection } from '@/store/connection';
import { useColors } from '@/constants/theme';
import { APP_VERSION_LABEL } from '@/constants/version';
import { useSessionStore } from '@/store/session';
import { useThemeStore } from '@/store/theme';
import { unregisterPushToken } from '@/utils/pushNotifications';

export function AppMenuButton() {
  const colors = useColors();
  const [visible, setVisible] = useState(false);
  const [changePasswordVisible, setChangePasswordVisible] = useState(false);
  const [updateVisible, setUpdateVisible] = useState(false);
  const user = useSessionStore((state) => state.user);
  const clearSession = useSessionStore((state) => state.clearSession);
  const darkMode = useThemeStore((state) => state.darkMode);
  const setDarkMode = useThemeStore((state) => state.setDarkMode);
  const christmasMode = useThemeStore((state) => state.christmasMode);
  const setChristmasMode = useThemeStore((state) => state.setChristmasMode);
  const queryClient = useQueryClient();

  const logout = async () => {
    try {
      await unregisterPushToken();
    } catch (error) {
      NativeAlert.alert('Could not unregister this phone', errorMessage(error));
    }

    queryClient.clear();
    try {
      await clearSession();
      setVisible(false);
    } catch (error) {
      NativeAlert.alert('Could not log out', errorMessage(error));
    }
  };

  const changeTheme = (value: boolean) => {
    void setDarkMode(value).catch((error: unknown) => {
      NativeAlert.alert('Could not save appearance', errorMessage(error));
    });
  };

  const changeChristmas = (value: boolean) => {
    void setChristmasMode(value).catch((error: unknown) => {
      NativeAlert.alert('Could not save Christmas theme', errorMessage(error));
    });
  };

  return <>
    <Pressable
      accessibilityRole="button"
      accessibilityLabel="Open AquaTrack menu"
      onPress={() => setVisible(true)}
      hitSlop={8}
      style={[styles.menuButton, { backgroundColor: colors.surfaceAlt, borderColor: colors.line }]}
    >
      <MaterialCommunityIcons name="menu" size={22} color={colors.oceanDeep} />
    </Pressable>
    <Modal visible={visible} transparent animationType="fade" onRequestClose={() => setVisible(false)}>
      <View style={styles.overlay}>
        <Pressable
          accessibilityRole="button"
          accessibilityLabel="Close menu"
          style={StyleSheet.absoluteFill}
          onPress={() => setVisible(false)}
        />
        <View style={[styles.menu, { backgroundColor: colors.surface, borderColor: colors.line }]}>
          <View style={styles.menuHeading}>
            <View style={{ flex: 1 }}>
              <Text style={[styles.brand, { color: colors.ink }]}>AquaTrack</Text>
              {!!user?.email && <Text style={[styles.email, { color: colors.muted }]}>{user.email}</Text>}
            </View>
            <Pressable
              accessibilityRole="button"
              accessibilityLabel="Close menu"
              onPress={() => setVisible(false)}
              hitSlop={8}
            >
              <MaterialCommunityIcons name="close" size={22} color={colors.muted} />
            </Pressable>
          </View>
          <View style={[styles.divider, { backgroundColor: colors.line }]} />
          <Pressable style={styles.menuRow} onPress={() => { setVisible(false); editConnection(); }}>
            <View style={styles.rowLabel}>
              <MaterialCommunityIcons name="wifi" size={20} color={colors.ocean} />
              <Text style={[styles.rowText, { color: colors.ink }]}>Connection settings</Text>
            </View>
          </Pressable>
          <Pressable
            accessibilityRole="button"
            style={({ pressed }) => [styles.menuRow, pressed && { opacity: 0.65 }]}
            onPress={() => { setVisible(false); setChangePasswordVisible(true); }}
          >
            <View style={styles.rowLabel}>
              <MaterialCommunityIcons name="lock-reset" size={20} color={colors.oceanDeep} />
              <Text style={[styles.rowText, { color: colors.ink }]}>Change password</Text>
            </View>
            <MaterialCommunityIcons name="chevron-right" size={18} color={colors.muted} />
          </Pressable>
          <View style={styles.menuRow}>
            <View style={styles.rowLabel}>
              <MaterialCommunityIcons name={darkMode ? 'weather-night' : 'white-balance-sunny'} size={19} color={colors.oceanDeep} />
              <Text style={[styles.rowText, { color: colors.ink }]}>Dark mode</Text>
            </View>
            <Switch
              accessibilityLabel="Dark mode"
              value={darkMode}
              onValueChange={changeTheme}
              trackColor={{ false: colors.neutralLight, true: colors.ocean }}
              thumbColor={colors.surface}
            />
          </View>
          <View style={styles.menuRow}>
            <View style={styles.rowLabel}>
              <MaterialCommunityIcons name="pine-tree" size={19} color={christmasMode ? colors.aqua : colors.oceanDeep} />
              <Text style={[styles.rowText, { color: colors.ink }]}>Christmas theme</Text>
            </View>
            <Switch
              accessibilityLabel="Christmas theme"
              value={christmasMode}
              onValueChange={changeChristmas}
              trackColor={{ false: colors.neutralLight, true: colors.aqua }}
              thumbColor={colors.surface}
            />
          </View>
          <Pressable
            accessibilityRole="button"
            accessibilityLabel="Update app. Check for newer AquaTrack releases."
            onPress={() => { setVisible(false); setUpdateVisible(true); }}
            style={({ pressed }) => [styles.menuRow, pressed && { opacity: 0.65 }]}
          >
            <View style={styles.rowLabel}>
              <MaterialCommunityIcons name="cellphone-arrow-down" size={19} color={colors.oceanDeep} />
              <Text style={[styles.rowText, { color: colors.ink }]}>Update app</Text>
            </View>
            <MaterialCommunityIcons name="chevron-right" size={18} color={colors.muted} />
          </Pressable>
          <Pressable
            accessibilityRole="button"
            onPress={() => void logout()}
            style={({ pressed }) => [styles.logout, { backgroundColor: colors.criticalLight }, pressed && { opacity: 0.75 }]}
          >
            <MaterialCommunityIcons name="logout" size={19} color={colors.critical} />
            <Text style={[styles.logoutText, { color: colors.critical }]}>Log out</Text>
          </Pressable>
          <Text style={[styles.version, { color: colors.muted }]}>AquaTrack {APP_VERSION_LABEL}</Text>
        </View>
      </View>
    </Modal>
    <ChangePasswordModal
      visible={changePasswordVisible}
      onClose={() => setChangePasswordVisible(false)}
    />
    <UpdateModal
      visible={updateVisible}
      onClose={() => setUpdateVisible(false)}
    />
  </>;
}

const styles = StyleSheet.create({
  menuButton: {
    width: 40,
    height: 40,
    alignItems: 'center',
    justifyContent: 'center',
    borderWidth: 1,
    borderRadius: 12,
  },
  overlay: {
    flex: 1,
    alignItems: 'flex-start',
    justifyContent: 'flex-start',
    paddingTop: 56,
    paddingHorizontal: 14,
    backgroundColor: 'rgba(7, 24, 31, 0.4)',
  },
  menu: {
    width: 300,
    maxWidth: '100%',
    padding: 16,
    borderWidth: 1,
    borderRadius: 16,
    elevation: 8,
    shadowColor: '#000000',
    shadowOffset: { width: 0, height: 5 },
    shadowOpacity: 0.2,
    shadowRadius: 12,
  },
  menuHeading: { flexDirection: 'row', alignItems: 'center', gap: 12, paddingBottom: 12 },
  brand: { fontSize: 17, fontWeight: '800' },
  email: { fontSize: 11, marginTop: 3 },
  divider: { height: 1, marginBottom: 6 },
  menuRow: { minHeight: 52, flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', gap: 12 },
  rowLabel: { flexDirection: 'row', alignItems: 'center', gap: 10 },
  rowText: { fontSize: 14, fontWeight: '700' },
  logout: { minHeight: 44, flexDirection: 'row', alignItems: 'center', justifyContent: 'center', gap: 9, marginTop: 8, borderRadius: 10 },
  logoutText: { fontSize: 13, fontWeight: '800' },
  version: { fontSize: 11, textAlign: 'center', marginTop: 10 },
});
