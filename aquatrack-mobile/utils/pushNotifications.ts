import Constants from 'expo-constants';
import * as Device from 'expo-device';
import * as Notifications from 'expo-notifications';
import { AndroidImportance } from 'expo-notifications';
import * as SecureStore from 'expo-secure-store';
import { Platform } from 'react-native';
import { api } from '@/api/client';

const PUSH_TOKEN_KEY = 'aquatrack.push-token';
const ANDROID_ALERT_CHANNEL_ID = 'alerts-v2';

export class PushPermissionDeniedError extends Error {
  constructor() {
    super('Notifications are disabled for AquaTrack. Enable them in your phone settings, then try again.');
    this.name = 'PushPermissionDeniedError';
  }
}

export class AndroidPushSetupError extends Error {
  constructor() {
    super(
      'Android push is not configured for this build. Add the Firebase google-services.json for com.didoyu.aquatrack to app config, then create and install a new development build.'
    );
    this.name = 'AndroidPushSetupError';
  }
}

Notifications.setNotificationHandler({
  handleNotification: async () => ({
    shouldShowBanner: true,
    shouldShowList: true,
    shouldPlaySound: true,
    shouldSetBadge: false,
  }),
});

export async function registerPushToken() {
  if (!Device.isDevice) {
    throw new Error('Push notifications require a physical phone or tablet.');
  }

  const projectId =
    Constants.easConfig?.projectId ?? Constants.expoConfig?.extra?.eas?.projectId;
  if (!projectId) {
    throw new Error('Set EXPO_PUBLIC_EAS_PROJECT_ID to your Expo project ID to enable push.');
  }

  if (Platform.OS === 'android' && !Constants.expoConfig?.android?.googleServicesFile) {
    throw new AndroidPushSetupError();
  }

  if (Platform.OS === 'android') {
    await Notifications.setNotificationChannelAsync(ANDROID_ALERT_CHANNEL_ID, {
      name: 'AquaTrack alerts',
      importance: AndroidImportance.HIGH,
    });
  }

  let permission = await Notifications.getPermissionsAsync();
  if (!permission.granted && permission.canAskAgain) {
    permission = await Notifications.requestPermissionsAsync();
  }
  if (!permission.granted) {
    throw new PushPermissionDeniedError();
  }

  let token: string;
  try {
    ({ data: token } = await Notifications.getExpoPushTokenAsync({ projectId }));
  } catch (error) {
    const message = error instanceof Error ? error.message : '';
    if (
      Platform.OS === 'android' &&
      (message.includes('Unable to get Firebase Messaging instance') ||
        message.includes('Default FirebaseApp is not initialized'))
    ) {
      throw new AndroidPushSetupError();
    }
    throw error;
  }
  await api.post('/push-tokens/', { token, platform: Platform.OS });
  await SecureStore.setItemAsync(PUSH_TOKEN_KEY, token);
  return token;
}

export async function unregisterPushToken() {
  const token = await SecureStore.getItemAsync(PUSH_TOKEN_KEY);
  if (!token) return;
  await api.delete('/push-tokens/', { data: { token } });
  await SecureStore.deleteItemAsync(PUSH_TOKEN_KEY);
}
