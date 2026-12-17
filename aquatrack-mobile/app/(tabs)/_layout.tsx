import { Redirect, Tabs } from 'expo-router';
import { MaterialCommunityIcons } from '@expo/vector-icons';
import { ActivityIndicator, View } from 'react-native';
import { useColors } from '@/constants/theme';
import { PushRegistration } from '@/components/PushRegistration';
import { useSessionStore } from '@/store/session';

export default function TabLayout() {
  const colors = useColors();
  const hydrated = useSessionStore((state) => state.hydrated);
  const user = useSessionStore((state) => state.user);
  if (!hydrated) return <View style={{ flex: 1, alignItems: 'center', justifyContent: 'center' }}><ActivityIndicator color={colors.ocean} /></View>;
  if (!user) return <Redirect href="/login" />;
  const isAdmin = user.is_superuser === true;

  return <>
    <PushRegistration />
    <Tabs screenOptions={{
    headerShown: false,
    tabBarActiveTintColor: colors.oceanDeep,
    tabBarInactiveTintColor: colors.muted,
    tabBarStyle: { height: 68, paddingTop: 7, paddingBottom: 8, borderTopColor: colors.line, backgroundColor: colors.surface },
    tabBarLabelStyle: { fontSize: isAdmin ? 9 : 10, fontWeight: '600' },
  }}>
    <Tabs.Screen name="index" options={{ title: isAdmin ? 'Dashboard' : 'Home', tabBarIcon: ({ color, size }) => <MaterialCommunityIcons name="water-outline" color={typeof color === 'number' ? undefined : color ?? undefined} size={size} /> }} />
    <Tabs.Screen name="usage" options={{ title: 'Usage', tabBarIcon: ({ color, size }) => <MaterialCommunityIcons name="chart-bar" color={typeof color === 'number' ? undefined : color ?? undefined} size={size} /> }} />
    <Tabs.Screen name="leaks" options={{ title: 'Leaks', tabBarIcon: ({ color, size }) => <MaterialCommunityIcons name="water-alert-outline" color={typeof color === 'number' ? undefined : color ?? undefined} size={size} /> }} />
    <Tabs.Screen name="alerts" options={{ title: 'Alerts', tabBarIcon: ({ color, size }) => <MaterialCommunityIcons name="bell-outline" color={typeof color === 'number' ? undefined : color ?? undefined} size={size} /> }} />
    <Tabs.Screen name="billing" options={{ title: 'Billing', tabBarIcon: ({ color, size }) => <MaterialCommunityIcons name="receipt-text-outline" color={typeof color === 'number' ? undefined : color ?? undefined} size={size} /> }} />
    <Tabs.Screen name="devices" options={{ href: isAdmin ? undefined : null, title: 'Devices', tabBarIcon: ({ color, size }) => <MaterialCommunityIcons name="access-point-network" color={typeof color === 'number' ? undefined : color ?? undefined} size={size} /> }} />
    </Tabs>
  </>;
}
